import pytest
from app.modules.hosted_recovery.domain.models import HostedRecoveryError
from app.modules.host_agent.tests.test_assignment_workspace import ROOT, assignment, workspace
from app.modules.host_agent.infrastructure.assignment_recovery import operator_point
from app.platform.sqlite_engine import create_sqlite_engine


def test_local_restore(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "deploy/hosted-mvp/local-test"))
    from local_recovery import build_local_recovery_service

    a = assignment(False)
    store = workspace(tmp_path.resolve())
    usage = store.prepare(a, create=True)
    paths = store.paths
    access = create_sqlite_engine(paths.control_root / "access.sqlite")
    backup = tmp_path.resolve() / "backup"
    service, catalog = build_local_recovery_service(
        control_root=paths.control_root,
        workspace_root=paths.workspace_root,
        scratch_root=paths.scratch_root,
        access_engine=access,
        application_dir=ROOT,
        assignment=a,
        backup_root=backup,
    )
    try:
        assert operator_point(service, a, False) is None
        proof = operator_point(service, a, True)
        assert proof.usage == usage
        assert operator_point(service, a, False) == proof
        for file in backup.rglob("*"):
            if file.is_file():
                file.write_bytes(b"broken")
        with pytest.raises(HostedRecoveryError):
            operator_point(service, a, False)

    finally:
        access.dispose()
        catalog.dispose()


def test_local_seal_survives_restart_and_binds_recipient(tmp_path, monkeypatch):
    import json
    from base64 import urlsafe_b64decode
    from hashlib import sha256
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from app.modules.hosted_admin.infrastructure.provision_ready import sealed_generation
    from app.modules.hosted_admin.tests.test_admin_control import APPLICATION

    monkeypatch.syspath_prepend(str(APPLICATION / "deploy/hosted-mvp/local-test"))
    from local_sender_key import initialize

    private = tmp_path / "private"
    public = tmp_path / "public"
    initialize(private, public)
    params = dict(
        deployment="dep",
        operator="op",
        origin="https://oak.epm.local",
        email="a@example.invalid",
        epoch=1,
        generation=1,
        invitation="inv",
        expires=100,
    )
    result = sealed_generation(X25519PublicKey.from_public_bytes(public.read_bytes()), params)
    initialize(private, public)
    raw = urlsafe_b64decode(result["payload"])
    shared = X25519PrivateKey.from_private_bytes(private.read_bytes()).exchange(
        X25519PublicKey.from_public_bytes(raw[:32])
    )
    cipher = AESGCM(
        HKDF(algorithm=SHA256(), length=32, salt=None, info=b"epm/invitation/v1").derive(shared)
    )
    aad = json.dumps(list(params.values()), separators=(",", ":")).encode()
    token = cipher.decrypt(raw[32:44], raw[44:], aad)
    assert sha256(token).hexdigest() == result["token_hash"]
    with pytest.raises(InvalidTag):
        cipher.decrypt(raw[32:44], raw[44:], aad.replace(b"a@", b"b@"))


def test_isolated_sibling_restores(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement

    monkeypatch.syspath_prepend(str(ROOT / "deploy/hosted-mvp/local-test"))
    from local_recovery import build_local_recovery_service

    left = assignment(False)
    right = assignment(True).model_copy(
        update={
            "deployment_id": left.deployment_id,
            "workspace_slug": "oak",
            "email_key": "identity-local-v1:oak@example.invalid",
        }
    )
    with ExitStack() as stack:

        def prepare(a):
            root = tmp_path.resolve() / a.workspace_id
            store = workspace(root)
            store.prepare(a, create=True)
            paths = store.paths
            access = create_sqlite_engine(paths.control_root / "access.sqlite")
            stack.callback(access.dispose)
            service, catalog = build_local_recovery_service(
                control_root=paths.control_root,
                workspace_root=paths.workspace_root,
                scratch_root=paths.scratch_root,
                access_engine=access,
                application_dir=ROOT,
                assignment=a,
                backup_root=root / "backup",
            )
            stack.callback(catalog.dispose)
            return service, operator_point(service, a, True)

        first, one = prepare(left)
        second, two = prepare(right)
        assert one.assignment != two.assignment
        for service, other in ((first, right), (second, left)):
            with pytest.raises(Disagreement):
                operator_point(service, other, False)
        assert operator_point(first, left, False) == one
        for entry in (tmp_path / left.workspace_id / "backup").rglob("*"):
            if entry.is_file():
                entry.write_bytes(b"corrupt")
        with pytest.raises(HostedRecoveryError):
            operator_point(first, left, False)
        assert operator_point(second, right, False) == two
