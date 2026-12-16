"""Shared native fixture inputs, independent of the disposable disk laboratory."""

from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from app.modules.host_agent.application.contracts import StartContainer
from app.modules.host_agent.application.dispatch import HostEffect
from app.modules.host_agent.application.effect_contracts import EffectIdentity
from app.platform.hosted_contracts.operations import OperationReference
from app.platform.hosted_contracts.values import WorkspaceScope


def verify_source(root):
    manifest = json.loads((root / "qualification-source.json").read_text())
    digest = sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    assert digest == manifest["source_sha256"], "Manifest identity changed"
    for name, digest in manifest["files"].items():
        assert not Path(name).is_absolute() and ".." not in Path(name).parts
        assert sha256((root / name).read_bytes()).hexdigest() == digest, name
    return manifest["source_sha256"]


def command(allocation):
    parent = OperationReference(
        deployment_id=str(uuid4()),
        scope=WorkspaceScope(operator_id=str(uuid4()), workspace_id=str(uuid4())),
        kind="provision",
        operation_id=str(uuid4()),
        idempotency_key="isolated-native-proof",
        request_hash="a" * 64,
    )
    effect = EffectIdentity(
        parent=parent,
        binding_id=allocation.binding_id,
        resource_generation=1,
        kind="start_container",
        slot="native_proof",
    )
    return HostEffect(
        effect=effect,
        access_epoch=1,
        expected_revision=1,
        payload=StartContainer(binding_id=allocation.binding_id),
    )
