"""H05.4 tests: operator-authorized restore, step-up confirmation, minimal recovery mode & fences."""

from __future__ import annotations

from pathlib import Path
import socket
import sqlite3
import tempfile
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from app.modules.portfolio.infrastructure.directory_reader import active_unit_count
from app.__main__ import _build_parser
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.application.identity_evidence import (
    IdentityBinding,
    ManagedObservation,
    RecentAuthGrant,
)
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
    create_minimal_recovery_app,
)
from app.modules.hosted_access.infrastructure.source_sessions import digest
from app.modules.hosted_recovery.tests.test_h05_backup_runner_and_alerting import (
    BIZ_SCHEMA,
    DEPLOYMENT_ID,
    OP_ID,
    WS_ID,
    _capture_cmd,
    _setup_workspace_fixture,
)
from app.modules.workspace.infrastructure.hosted_recovery import (
    HostedWorkspaceRecoveryService,
    RestoreDeniedError,
    RestoreNotFoundError,
)
from app.platform.hosted_contracts.authority import OperatorAuthority, OperatorRestoreAuthority
from app.platform.hosted_contracts.operations import OperationState
from app.platform.hosted_contracts.values import WorkspaceScope

SOURCE_ORIGIN = "https://alpha.epmdemo.xyz"
CENTRAL_ORIGIN = "https://auth.epmdemo.xyz"


def _enable_access_and_create_session(
    acc_engine,
    *,
    clock_ms: int,
    cookie_value: str,
    csrf_value: str,
    managed_session_id: str | None = None,
    epoch: int = 1,
) -> tuple[str, str]:
    session_id = str(uuid4())
    managed_id = managed_session_id or str(uuid4())
    with acc_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE access_meta SET subject = 'sub-alpha', effective_access = 'enabled', "
                "access_epoch = :epoch, revision = revision + 1 WHERE id = 1"
            ),
            {"epoch": epoch},
        )
        meta_row = (
            conn.execute(
                text(
                    "SELECT operator_id, issuer, email_key, session_generation "
                    "FROM access_meta WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
        gen = int(meta_row["session_generation"])
        existing_member = conn.execute(
            text("SELECT member_id FROM workspace_members WHERE member_id = :mid"),
            {"mid": meta_row["operator_id"]},
        ).scalar_one_or_none()
        if existing_member is None:
            conn.execute(
                text(
                    "INSERT INTO workspace_members ("
                    "member_id, operator_id, issuer, subject, email_key, display_name, "
                    "role, status, session_generation, invited_by_member_id, joined_at, "
                    "removed_at, removed_by_member_id, revision"
                    ") VALUES ("
                    ":op, :op, :issuer, 'sub-alpha', :email, 'Workspace Primary', "
                    "'primary', 'active', 1, NULL, :now, NULL, NULL, 1)"
                ),
                {
                    "op": meta_row["operator_id"],
                    "issuer": meta_row["issuer"],
                    "email": meta_row["email_key"],
                    "now": clock_ms,
                },
            )
        conn.execute(
            text(
                "INSERT INTO access_sessions ("
                "session_hash, csrf_hash, member_id, member_session_generation, "
                "actor_subject, handoff_id, generation, access_epoch, "
                "issued_at, expires_at, managed_valid_until, last_seen_at, revoked_at, "
                "session_id, managed_session_id, managed_observation_revision, "
                "revocation_valid_until, remembered_until, remembered, display_label, "
                "renewed_from_session_id"
                ") VALUES ("
                ":shash, :chash, :mid, 1, 'sub-alpha', :hid, :gen, :epoch, :now, :exp, :exp, "
                ":now, NULL, :sid, :msid, 1, :exp, :exp, 0, 'Test Device', NULL)"
            ),
            {
                "shash": digest(cookie_value),
                "chash": digest(csrf_value),
                "mid": meta_row["operator_id"],
                "hid": str(uuid4()),
                "gen": gen,
                "epoch": epoch,
                "now": clock_ms,
                "exp": clock_ms + 3_600_000,
                "sid": session_id,
                "msid": managed_id,
            },
        )
    return session_id, managed_id


def _make_binding(acc_engine) -> IdentityBinding:
    with acc_engine.connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT binding_id, resource_generation, access_epoch, revision "
                    "FROM access_meta WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
    return IdentityBinding(
        deployment_id=DEPLOYMENT_ID,
        scope=WorkspaceScope(operator_id=OP_ID, workspace_id=WS_ID),
        binding_id=row["binding_id"],
        resource_generation=int(row["resource_generation"]),
        access_epoch=int(row["access_epoch"]),
        assignment_revision=int(row["revision"]),
        registered_origin_id="00000000-0000-4000-8000-000000000099",
        target_origin=SOURCE_ORIGIN,
        issuer="firebase:epm-demo",
        subject="sub-alpha",
    )


def _build_recovery_test_client(env, *, recovery_mode: bool = True):
    from app.modules.hosted_access.infrastructure.usage_accounting import read_subscription_policy

    acc_engine = env["acc_engine"]
    binding = _make_binding(acc_engine)
    source_key = Ed25519PrivateKey.generate()
    central_key = Ed25519PrivateKey.generate()
    source_signer = IdentitySigner("src-key-1", source_key)
    central_signer = IdentitySigner("central-key-1", central_key)

    # Bind a private AF_UNIX listener in /tmp (short path for macOS).
    sock_tmp = tempfile.TemporaryDirectory(dir="/tmp", prefix="epm-rec-")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(Path(sock_tmp.name) / "id.sock"))
    listener.listen()

    class _NoopCentral:
        pass

    inputs = OperatorIdentityInputs(
        engine=acc_engine,
        binding=lambda: _make_binding(acc_engine),
        signer=source_signer,
        central_key=lambda b, issuer, kid: (
            central_key.public_key()
            if (b, issuer, kid) == (_make_binding(acc_engine), "central_identity", "central-key-1")
            else None
        ),
        central=_NoopCentral(),
        clock=env["clock"],
        listener=listener,
        relay_uid=0,
        source_origin=SOURCE_ORIGIN,
        central_origin=CENTRAL_ORIGIN,
        support_contact="support@epmdemo.xyz",
        usage_reader=lambda: None,
        subscription_reader=lambda: read_subscription_policy(acc_engine, env["clock"]()),
        protection_reader=env["service"].protection_section,
        recovery_service=env["service"],
        recovery_mode=recovery_mode,
    )
    app = create_minimal_recovery_app(inputs)

    def _cleanup():
        listener.close()
        sock_tmp.cleanup()

    return app, binding, central_signer, _cleanup


def _issue_recent_grant(
    *,
    central_signer: IdentitySigner,
    binding: IdentityBinding,
    session_id: str,
    challenge_id: str,
    request_hash: str,
    now_ms: int,
) -> str:
    grant = RecentAuthGrant(
        binding=binding,
        issuer_service="central_identity",
        key_id="central-key-1",
        issued_at=now_ms,
        expires_at=now_ms + 240_000,
        operation_id=challenge_id,
        session_id=session_id,
        request_hash=request_hash,
        nonce_hash=digest(challenge_id),
        managed=ManagedObservation(
            managed_session_id=str(uuid4()),
            revision=1,
            issuer=binding.issuer,
            subject=binding.subject,
            method="google",
            purpose="operator",
            operator_id=OP_ID,
            email_verified=True,
            authenticated_at=now_ms,
            mfa_verified_at=None,
            issued_at=now_ms,
            provider_valid_until=now_ms + 300_000,
            remembered_until=now_ms + 3_600_000,
            checked_at=now_ms,
            valid_until=now_ms + 240_000,
            revoked=False,
        ),
    )
    return central_signer.sign(grant).get_secret_value()


def test_corrupt_business_recovery_mode_and_operator_step_up_exact_confirmation(tmp_path: Path):
    env = _setup_workspace_fixture(tmp_path)
    service: HostedWorkspaceRecoveryService = env["service"]
    clock = env["clock"]

    # 1. Capture a verified backup of the healthy workspace.
    out1 = service.execute(*_capture_cmd("cap-before-corrupt"))
    assert out1.state == OperationState.SUCCEEDED and out1.result is not None
    point_id = out1.result.point_id

    # 2. Corrupt the business DB -> startup detects minimal recovery mode, never creates empty DB.
    env["biz_db"].write_bytes(b"CORRUPTED-SQLITE-HEADER")
    startup = service.detect_startup_mode()
    assert startup.mode == "recovery"
    assert startup.reason == "business_database_unreadable"

    app, _binding, central_signer, cleanup = _build_recovery_test_client(env, recovery_mode=True)
    try:
        cookie_name = IdentityCookiePolicy().operator
        cookie_val = "A" * 43
        csrf_val = "C" * 43
        session_id, _ = _enable_access_and_create_session(
            env["acc_engine"], clock_ms=clock.now, cookie_value=cookie_val, csrf_value=csrf_val
        )
        client = TestClient(app, base_url=SOURCE_ORIGIN)
        headers_get = {"cookie": f"{cookie_name}={cookie_val}"}
        headers_post = {
            "cookie": f"{cookie_name}={cookie_val}",
            "origin": SOURCE_ORIGIN,
            "x-epm-csrf": csrf_val,
        }

        from unittest.mock import patch
        from sqlalchemy import Engine

        connect = Engine.connect

        def guarded_connect(engine):
            assert engine.url.database != str(env["biz_db"])
            return connect(engine)

        with patch.object(Engine, "connect", guarded_connect):
            response = client.get("/api/hosted/settings", headers=headers_get)
        assert response.status_code == 200
        settings = response.json()
        assert settings["usage"]["state"] == "unavailable"
        terms = settings["subscription"]
        assert terms["plan"] == "pilot" and terms["lifecycle"] == "active"
        assert terms["measurement_state"] == "unavailable"
        assert all(
            terms[key] is None
            for key in ("active_units", "measured_at", "available_units", "overage")
        )

        # Business API returns 503 recovery_mode_active while recovery API works.
        biz_resp = client.get("/api/properties", headers=headers_get)
        assert biz_resp.status_code == 503
        assert biz_resp.json()["code"] == "recovery_mode_active"

        # Status & points endpoints work in recovery mode.
        status_resp = client.get("/api/hosted/recovery/status", headers=headers_get)
        assert status_resp.status_code == 200
        assert status_resp.json()["mode"] == "recovery"
        assert status_resp.json()["startup"]["reason"] == "business_database_unreadable"

        points_resp = client.get("/api/hosted/recovery/points", headers=headers_get)
        assert points_resp.status_code == 200
        assert points_resp.json()["items"][0]["resource_id"] == point_id

        # Preview generates exactRequestHash + stepUpChallengeId.
        prev_resp = client.post(
            "/api/hosted/recovery/preview",
            json={"point_id": point_id},
            headers=headers_post,
        )
        assert prev_resp.status_code == 200
        preview_data = prev_resp.json()
        preview_id = preview_data["previewId"]
        exact_hash = preview_data["exactRequestHash"]
        challenge_id = preview_data["stepUpChallengeId"]
        resumed = client.post(
            "/api/hosted/recovery/resume", json={"challenge_id": challenge_id}, headers=headers_post
        )
        assert resumed.json() == preview_data
        assert (
            client.post(
                "/api/hosted/recovery/resume",
                json={"challenge_id": "unknown"},
                headers=headers_post,
            ).status_code
            == 403
        )

        # Confirm with wrong/forged step-up grant -> rejected (401).
        bad_confirm = client.post(
            "/api/hosted/recovery/confirm",
            json={
                "point_id": point_id,
                "preview_id": preview_id,
                "idempotency_key": "restore-bad-1",
                "recent_auth_grant": "forged.grant.token.value.00000000",
            },
            headers=headers_post,
        )
        assert bad_confirm.status_code == 401

        # Confirm with valid RecentAuthGrant bound to exactRequestHash -> succeeds!
        grant_token = _issue_recent_grant(
            central_signer=central_signer,
            binding=_make_binding(env["acc_engine"]),
            session_id=session_id,
            challenge_id=challenge_id,
            request_hash=exact_hash,
            now_ms=clock.now,
        )
        confirm_resp = client.post(
            "/api/hosted/recovery/confirm",
            json={
                "point_id": point_id,
                "preview_id": preview_id,
                "idempotency_key": "restore-ok-1",
                "recent_auth_grant": grant_token,
            },
            headers=headers_post,
        )
        assert confirm_resp.status_code == 200
        op_id = confirm_resp.json()["operation"]["operation_id"]
        assert confirm_resp.json()["state"] == "succeeded"

        # Old session was revoked by verify_restore_binding (access_epoch advanced to 2).
        revoked_resp = client.get("/api/hosted/recovery/status", headers=headers_get)
        assert revoked_resp.status_code == 401

        # Damaged incarnation-1 is preserved intact as forensic_damaged; incarnation-2 is now active!
        assert env["biz_db"].read_bytes() == b"CORRUPTED-SQLITE-HEADER"
        new_startup = service.detect_startup_mode()
        assert new_startup.mode == "normal"
        assert new_startup.active_business_ref == "incarnation-2"
        assert new_startup.pending_acceptance_id == op_id

        # Replaying the consumed preview/grant fails.
        clock.advance(1000)
        cookie_val_2 = "B" * 43
        csrf_val_2 = "D" * 43
        _enable_access_and_create_session(
            env["acc_engine"],
            clock_ms=clock.now,
            cookie_value=cookie_val_2,
            csrf_value=csrf_val_2,
            epoch=2,
        )
        headers_post_2 = {
            "cookie": f"{cookie_name}={cookie_val_2}",
            "origin": SOURCE_ORIGIN,
            "x-epm-csrf": csrf_val_2,
        }
        replay_resp = client.post(
            "/api/hosted/recovery/confirm",
            json={
                "point_id": point_id,
                "preview_id": preview_id,
                "idempotency_key": "restore-replay-2",
                "recent_auth_grant": grant_token,
            },
            headers=headers_post_2,
        )
        assert replay_resp.status_code == 403

        # Fresh post-restore session inspects operation & accepts restore.
        op_resp = client.get(
            f"/api/hosted/recovery/operations/{op_id}",
            headers={"cookie": f"{cookie_name}={cookie_val_2}"},
        )
        assert op_resp.status_code == 200
        assert op_resp.json()["phase"] == "switched"
        assert op_resp.json()["priorTreeKind"] == "forensic_damaged"

        accept_resp = client.post(
            "/api/hosted/recovery/accept",
            json={"operation_id": op_id},
            headers=headers_post_2,
        )
        assert accept_resp.status_code == 200
        assert accept_resp.json()["phase"] == "accepted"
    finally:
        cleanup()


def test_cross_workspace_replay_path_key_denial(tmp_path: Path):
    env = _setup_workspace_fixture(tmp_path)
    service: HostedWorkspaceRecoveryService = env["service"]
    out = service.execute(*_capture_cmd("cap-1"))
    assert out.result is not None
    point_id = out.result.point_id

    # Foreign workspace actor is denied preview.
    foreign_actor = OperatorAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=WorkspaceScope(operator_id=str(uuid4()), workspace_id=str(uuid4())),
        identity_proof_ref="session:foreign",
    )
    with pytest.raises(RestoreDeniedError):
        service.preview_restore(foreign_actor, point_id=point_id)

    # Unknown / foreign point_id raises RestoreNotFoundError.
    own_actor = OperatorAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=WorkspaceScope(operator_id=OP_ID, workspace_id=WS_ID),
        identity_proof_ref=f"session:{OP_ID}",
    )
    with pytest.raises(RestoreNotFoundError):
        service.preview_restore(own_actor, point_id=str(uuid4()))

    # Extra caller-supplied path/key fields are rejected by strict HTTP contract (400).
    app, _, _, cleanup = _build_recovery_test_client(env, recovery_mode=False)
    try:
        cookie_name = IdentityCookiePolicy().operator
        cookie_val = "k" * 43
        csrf_val = "s" * 43
        _enable_access_and_create_session(
            env["acc_engine"],
            clock_ms=env["clock"].now,
            cookie_value=cookie_val,
            csrf_value=csrf_val,
        )
        client = TestClient(app, base_url=SOURCE_ORIGIN)
        resp = client.post(
            "/api/hosted/recovery/preview",
            json={"point_id": point_id, "destination_path": "/etc/passwd"},
            headers={
                "cookie": f"{cookie_name}={cookie_val}",
                "origin": SOURCE_ORIGIN,
                "x-epm-csrf": csrf_val,
            },
        )
        assert resp.status_code == 400
    finally:
        cleanup()


def _prepare_restore_retry(tmp_path, *, extra_suite=False, resolved=False):
    env = _setup_workspace_fixture(tmp_path)
    if extra_suite:
        with sqlite3.connect(env["biz_db"]) as db:
            db.execute("INSERT INTO spaces VALUES ('s2','p1','active')")
    service = env["service"]
    point_id = service.execute(*_capture_cmd("prepare-retry")).result.point_id
    if resolved:
        with sqlite3.connect(env["biz_db"]) as db:
            db.execute("UPDATE spaces SET status='archived' WHERE id='s2'")
    scope = WorkspaceScope(operator_id=OP_ID, workspace_id=WS_ID)
    actor = OperatorAuthority(
        deployment_id=DEPLOYMENT_ID, scope=scope, identity_proof_ref="session:owner"
    )
    preview = service.preview_restore(actor, point_id=point_id)
    confirm_actor = OperatorRestoreAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=scope,
        identity_proof_ref="session:owner",
        step_up_ref="stepup:owner",
        step_up_at=env["clock"].now,
        confirmed_request_hash=preview.exact_request_hash,
    )
    kwargs = dict(
        point_id=point_id,
        preview_id=preview.preview_id,
        idempotency_key="restore-preparation-retry",
        authorized_subject="owner",
    )

    return env, preview, confirm_actor, kwargs


def test_restore_preparation_preserves_existing_target(tmp_path):
    env, _, actor, kwargs = _prepare_restore_retry(tmp_path)
    service = env["service"]
    target = service.workspace_root / "incarnation-2"
    target.mkdir()
    marker = target / "existing"
    marker.write_text("preserve")
    assert service.confirm_restore(actor, **kwargs).state == OperationState.FAILED
    assert marker.read_text() == "preserve"


def test_restore_preparation_rollback_keeps_preview_available(tmp_path, monkeypatch):
    env, preview, confirm_actor, kwargs = _prepare_restore_retry(tmp_path)
    service = env["service"]

    def fail(*_args, **_kwargs):
        raise sqlite3.OperationalError("Transient audit write failure")

    with monkeypatch.context() as patch:
        patch.setattr(service, "_record_audit", fail)
        with pytest.raises(sqlite3.OperationalError, match="Transient"):
            service.confirm_restore(confirm_actor, **kwargs)
    assert service.get_preview(preview.preview_id) == preview
    with env["rec_engine"].connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM restore_operations")) == 0
    result = service.confirm_restore(confirm_actor, **kwargs)
    assert result.state == OperationState.SUCCEEDED
    assert service.get_preview(preview.preview_id) is None
    assert service.confirm_restore(confirm_actor, **kwargs).operation == result.operation


def _enable_source_fence(env):
    service = env["service"]
    clock = env["clock"]
    from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle

    engine = env["acc_engine"]
    service.source_lifecycle = SourceLifecycle(
        engine, mutation=engine.begin, binding=lambda: _make_binding(engine), clock=clock
    )


def test_process_loss_before_switch_remains_fenced(tmp_path: Path):
    env = _setup_workspace_fixture(tmp_path)
    service: HostedWorkspaceRecoveryService = env["service"]
    clock = env["clock"]

    out1 = service.execute(*_capture_cmd("cap-v1"))
    assert out1.result is not None
    point_v1 = out1.result.point_id

    # Mutate business DB after point_v1 so we can verify rollback + healthy pre-state preservation.
    conn = sqlite3.connect(env["biz_db"])
    try:
        conn.execute("INSERT INTO properties VALUES ('p-after', 'Post-Backup Villa')")
        conn.commit()
    finally:
        conn.close()

    own_scope = WorkspaceScope(operator_id=OP_ID, workspace_id=WS_ID)
    own_actor = OperatorAuthority(
        deployment_id=DEPLOYMENT_ID, scope=own_scope, identity_proof_ref=f"session:{OP_ID}"
    )

    import multiprocessing
    import os

    prev_fail = service.preview_restore(own_actor, point_id=point_v1)
    restore_actor_fail = OperatorRestoreAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=own_scope,
        identity_proof_ref=f"session:{OP_ID}",
        step_up_ref="stepup:fail-test",
        step_up_at=clock.now,
        confirmed_request_hash=prev_fail.exact_request_hash,
    )

    def interrupt():
        _enable_source_fence(env)
        service.confirm_restore(
            restore_actor_fail,
            point_id=point_v1,
            preview_id=prev_fail.preview_id,
            idempotency_key="restore-crash-1",
            authorized_subject="op-alpha",
            before_switch_hook=lambda _: os._exit(73),
        )

    child = multiprocessing.get_context("fork").Process(target=interrupt)
    child.start()
    child.join(20)
    assert child.exitcode == 73
    for key in ("rec_engine", "acc_engine"):
        env[key].dispose()
    service.reconcile_startup()
    assert service.detect_startup_mode().reason == "interrupted_restore_present"
    with env["acc_engine"].connect() as conn:
        assert conn.scalar(text("SELECT maintenance_operation_id FROM access_meta WHERE id=1"))
    with env["rec_engine"].connect() as conn:
        assert (
            conn.scalar(text("SELECT active_business_ref FROM recovery_meta WHERE id=1"))
            == "incarnation-1"
        )
    with sqlite3.connect(env["biz_db"]) as conn:
        assert conn.execute("SELECT name FROM properties WHERE id='p-after'").fetchone() == (
            "Post-Backup Villa",
        )
    replay = service.confirm_restore(
        restore_actor_fail,
        point_id=point_v1,
        preview_id=prev_fail.preview_id,
        idempotency_key="restore-crash-1",
        authorized_subject="op-alpha",
    )
    assert replay.state != OperationState.SUCCEEDED
    assert service.detect_startup_mode().reason == "interrupted_restore_present"


def test_crash_safe_locator_switch_rollback_and_healthy_prior_tree(tmp_path: Path):
    env = _setup_workspace_fixture(tmp_path)
    service: HostedWorkspaceRecoveryService = env["service"]
    clock = env["clock"]

    out1 = service.execute(*_capture_cmd("cap-v1"))
    assert out1.result is not None
    point_v1 = out1.result.point_id

    # Mutate business DB after point_v1 so we can verify rollback + healthy pre-state preservation.
    conn = sqlite3.connect(env["biz_db"])
    try:
        conn.execute("INSERT INTO properties VALUES ('p-after', 'Post-Backup Villa')")
        conn.commit()
    finally:
        conn.close()

    own_scope = WorkspaceScope(operator_id=OP_ID, workspace_id=WS_ID)
    own_actor = OperatorAuthority(
        deployment_id=DEPLOYMENT_ID, scope=own_scope, identity_proof_ref=f"session:{OP_ID}"
    )

    # 1. Crash before atomic switch -> staging removed, active_business_ref untouched, needs_attention.
    prev_fail = service.preview_restore(own_actor, point_id=point_v1)
    restore_actor_fail = OperatorRestoreAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=own_scope,
        identity_proof_ref=f"session:{OP_ID}",
        step_up_ref="stepup:fail-test",
        step_up_at=clock.now,
        confirmed_request_hash=prev_fail.exact_request_hash,
    )

    def _simulate_crash(_target: Path) -> None:
        raise RuntimeError("Simulated power loss before switchover")

    failed_out = service.confirm_restore(
        restore_actor_fail,
        point_id=point_v1,
        preview_id=prev_fail.preview_id,
        idempotency_key="restore-crash-1",
        authorized_subject="op-alpha",
        before_switch_hook=_simulate_crash,
    )
    assert failed_out.state == OperationState.FAILED
    assert not (tmp_path / "workspace/incarnation-2").exists()
    detail_fail = service.restore_operation_detail(failed_out.operation.operation_id)
    assert detail_fail is not None and detail_fail.phase == "needs_attention"
    with env["rec_engine"].connect() as rec_conn:
        active_ref = rec_conn.execute(
            text("SELECT active_business_ref FROM recovery_meta WHERE id = 1")
        ).scalar_one()
    assert active_ref == "incarnation-1"

    # 2. Clean restore over healthy workspace -> incarnation-1 retained as healthy_pre_state!
    prev_ok = service.preview_restore(own_actor, point_id=point_v1)
    restore_actor_ok = OperatorRestoreAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=own_scope,
        identity_proof_ref=f"session:{OP_ID}",
        step_up_ref="stepup:ok-test",
        step_up_at=clock.now,
        confirmed_request_hash=prev_ok.exact_request_hash,
    )
    ok_out = service.confirm_restore(
        restore_actor_ok,
        point_id=point_v1,
        preview_id=prev_ok.preview_id,
        idempotency_key="restore-clean-2",
        authorized_subject="op-alpha",
    )
    assert ok_out.state == OperationState.SUCCEEDED
    detail_ok = service.restore_operation_detail(ok_out.operation.operation_id)
    assert detail_ok is not None
    assert detail_ok.phase == "switched"
    assert detail_ok.prior_tree_kind == "healthy_pre_state"
    # Prior healthy DB still has 'p-after'; restored incarnation-2 has only 'p1' in database/!
    assert (tmp_path / "workspace/incarnation-2/workspace.json").is_file()
    c_old = sqlite3.connect(tmp_path / "workspace/incarnation-1/property-management.sqlite")
    c_new = sqlite3.connect(
        tmp_path / "workspace/incarnation-2/database/property-management.sqlite"
    )
    try:
        assert {r[0] for r in c_old.execute("SELECT id FROM properties")} == {"p1", "p-after"}
        assert {r[0] for r in c_new.execute("SELECT id FROM properties")} == {"p1"}
    finally:
        c_old.close()
        c_new.close()


def test_admin_outage_independence_and_reconstruct_catalog(tmp_path: Path):
    env = _setup_workspace_fixture(tmp_path)
    service: HostedWorkspaceRecoveryService = env["service"]

    out1 = service.execute(*_capture_cmd("cap-recon-1"))
    assert out1.result is not None
    point_id = out1.result.point_id

    # Simulate catalog loss in a fresh recovery.sqlite (zero Admin DB involved).
    fresh_rec_dir = tmp_path / "fresh-control"
    fresh_rec_dir.mkdir(mode=0o700)
    fresh_rec_db = fresh_rec_dir / "recovery.sqlite"
    from app.platform.hosted_schema import initialize_store
    from app.platform.schema_resources import HostedStore
    from app.platform.sqlite_engine import create_sqlite_engine
    from app.modules.workspace.infrastructure.hosted_recovery import kms_ref_to_db_ref
    from app.modules.hosted_recovery.tests.test_h05_backup_runner_and_alerting import (
        ACC_SCHEMA,
        APP_DIR,
        KMS_KEY,
    )

    initialize_store(HostedStore.RECOVERY, fresh_rec_db, application_directory=APP_DIR)
    fresh_rec_engine = create_sqlite_engine(fresh_rec_db)
    with fresh_rec_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO recovery_meta ("
                "id, workspace_id, deployment_ref, source_generation, restore_generation, "
                "active_business_ref, encryption_key_ref, namespace_prefix, revision"
                ") VALUES (1, :ws, :dep, 1, 1, 'incarnation-1', :kref, :pref, 1)"
            ),
            {
                "ws": WS_ID,
                "dep": f"dep:{DEPLOYMENT_ID}",
                "kref": kms_ref_to_db_ref(KMS_KEY),
                "pref": f"deployments/{DEPLOYMENT_ID}/operators/{OP_ID}/",
            },
        )
        conn.execute(
            text(
                "INSERT INTO backup_state ("
                "id, last_point_id, protected_business_revision, protected_files_generation, "
                "protected_source_generation, protection_state, dirty_since, last_checked_at, "
                "last_backup_attempt_at, consecutive_failures, last_error_code, revision"
                ") VALUES (1, NULL, NULL, NULL, NULL, 'unknown', NULL, NULL, NULL, 0, NULL, 1)"
            )
        )

    fresh_service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        recovery_engine=fresh_rec_engine,
        access_engine=env["acc_engine"],
        backup_engine=env["backup_engine"],
        operator_id=OP_ID,
        workspace_id=WS_ID,
        deployment_id=DEPLOYMENT_ID,
        workspace_root=tmp_path / "workspace",
        scratch_root=env["scratch"],
        release_ref="rel-2026-11-22",
        business_schema_revision=BIZ_SCHEMA,
        access_schema_revision=ACC_SCHEMA,
        clock=env["clock"],
    )
    own_actor = OperatorAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=WorkspaceScope(operator_id=OP_ID, workspace_id=WS_ID),
        identity_proof_ref=f"session:{OP_ID}",
    )
    reconstructed = fresh_service.reconstruct_catalog(own_actor)
    assert reconstructed.scanned_manifests == 1
    assert reconstructed.imported_points == [point_id]


def test_no_offline_workspace_bypass():
    """Verify CLI exposes zero offline hosted workspace restore/decrypt/export bypass commands."""
    parser = _build_parser()
    subparsers = next(
        a for a in parser._actions if hasattr(a, "choices") and isinstance(a.choices, dict)
    )
    commands = set(subparsers.choices.keys())
    forbidden = {
        "hosted-restore",
        "hosted-decrypt",
        "hosted-export",
        "hosted-publish-backup",
        "hosted-recovery-bundle",
        "hosted-unpack-recovery-bundle",
        "hosted-recovery-status",
    }
    assert commands.isdisjoint(forbidden)


def test_binding_failure_after_switch_preserves_both_trees_and_fence(tmp_path, monkeypatch):
    env, _, actor, kwargs = _prepare_restore_retry(tmp_path)
    service = env["service"]

    _enable_source_fence(env)

    def unavailable(*, point_id, op_id):
        raise RuntimeError("Binding service unavailable")

    monkeypatch.setattr(service, "_run_verify_restore_binding", unavailable)
    result = service.confirm_restore(actor, **kwargs)
    assert result.state == OperationState.NEEDS_ATTENTION
    operation_id = result.operation.operation_id
    assert service.restore_operation_detail(operation_id).phase == "switched"
    assert env["biz_db"].is_file()
    assert (service.workspace_root / "incarnation-2/database/property-management.sqlite").is_file()
    with env["rec_engine"].connect() as connection:
        assert (
            connection.scalar(text("SELECT active_business_ref FROM recovery_meta WHERE id=1"))
            == "incarnation-2"
        )
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM recovery_audit WHERE operation_id=:id AND action='restore_failed'"
                ),
                {"id": operation_id},
            )
            == 1
        )
    with env["acc_engine"].connect() as connection:
        assert (
            connection.scalar(text("SELECT maintenance_operation_id FROM access_meta WHERE id=1"))
            == operation_id
        )


@pytest.mark.parametrize("prior", ["first", "continuous", "resolved"])
def test_restore_recounts_under_fence_and_preserves_current_limit(tmp_path, prior):
    env, _, actor, kwargs = _prepare_restore_retry(
        tmp_path, extra_suite=True, resolved=prior == "resolved"
    )
    with env["acc_engine"].begin() as db:
        db.execute(text("UPDATE access_meta SET plan_code='custom',max_units=1,policy_revision=2"))
        if prior != "first":
            db.execute(
                text(
                    "UPDATE usage_state SET restored_units=2, restored_units_at=1, overage_since=1"
                )
            )
    result = env["service"].confirm_restore(actor, **kwargs)
    assert result.state == OperationState.SUCCEEDED
    with env["acc_engine"].connect() as db:
        row = db.execute(
            text("""SELECT restored_units, restored_units_at, overage_since, max_units,
            policy_revision,maintenance_operation_id FROM usage_state JOIN access_meta USING(id)""")
        ).one()
        assert row.restored_units == 2
        assert row.restored_units_at == env["clock"].now
        assert row.overage_since == (1 if prior == "continuous" else row.restored_units_at)
        assert (row.max_units, row.policy_revision, row.maintenance_operation_id) == (1, 2, None)


def test_prior_overage_reads_committed_wal_and_retains_timer_on_corruption(tmp_path):
    from types import SimpleNamespace
    from contextlib import closing
    from app.modules.hosted_access.infrastructure.restored_units import _overage_start

    prior = tmp_path / "prior.sqlite"
    meta = SimpleNamespace(max_units=1, overage_since=1)
    with closing(sqlite3.connect(prior)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.executescript("""
        CREATE TABLE properties (id TEXT, status TEXT);
        CREATE TABLE spaces (id TEXT, property_id TEXT, status TEXT);
        INSERT INTO properties VALUES ('p','active');
        INSERT INTO spaces VALUES ('a','p','active'),('b','p','active');
        PRAGMA wal_checkpoint(TRUNCATE);
        """)
        assert _overage_start(meta, 2, prior, 99, active_unit_count) == 1
        db.execute("UPDATE spaces SET status='archived' WHERE id='b'")
        db.commit()
        assert Path(str(prior) + "-wal").stat().st_size > 0
        assert _overage_start(meta, 2, prior, 99, active_unit_count) == 99
    prior.write_bytes(b"unreadable")
    assert _overage_start(meta, 2, prior, 99, active_unit_count) == 1


@pytest.mark.parametrize("failure", ["recount", "publication", "lookup"])
def test_switched_restore_retries_after_restart(tmp_path, failure, monkeypatch):
    env, _, actor, kwargs = _prepare_restore_retry(tmp_path, extra_suite=True, resolved=True)
    service = env["service"]
    _enable_source_fence(env)
    with env["acc_engine"].begin() as db:
        db.execute(text("UPDATE access_meta SET plan_code='custom',max_units=1,policy_revision=2"))
        db.execute(
            text("UPDATE usage_state SET restored_units=2, restored_units_at=1, overage_since=1")
        )
    snapshots = []

    def count(db):
        snapshots.append(Path(db.exec_driver_sql("PRAGMA database_list").first().file))
        if failure in ("recount", "lookup") and len(snapshots) == 1:
            raise RuntimeError("Temporary recount failure")
        return active_unit_count(db)

    service.unit_counter = count
    audit = service._record_audit

    def fail_publish(*args, **fields):
        if fields["action"] == "restore_switched":
            raise RuntimeError("Publication interrupted")
        return audit(*args, **fields)

    if failure == "publication":
        monkeypatch.setattr(service, "_record_audit", fail_publish)
    pending = service.confirm_restore(actor, **kwargs)
    op = pending.operation.operation_id
    assert pending.state == OperationState.NEEDS_ATTENTION
    assert service.detect_runtime_mode().interrupted_restore_id == op
    assert service.detect_startup_mode().pending_acceptance_id is None
    with pytest.raises(RestoreDeniedError):
        service.accept_restore(actor, operation_id=op)
    with env["acc_engine"].connect() as db:
        assert db.scalar(text("SELECT maintenance_operation_id FROM access_meta")) == (
            op if failure in ("recount", "lookup") else None
        )
    restarted = HostedWorkspaceRecoveryService(
        unit_counter=count,
        recovery_engine=env["rec_engine"],
        access_engine=env["acc_engine"],
        backup_engine=service.backup_engine,
        operator_id=OP_ID,
        workspace_id=WS_ID,
        deployment_id=DEPLOYMENT_ID,
        workspace_root=service.workspace_root,
        scratch_root=env["scratch"],
        release_ref=service.release_ref,
        business_schema_revision=BIZ_SCHEMA,
        access_schema_revision=service.access_schema_revision,
        clock=env["clock"],
        source_lifecycle=service.source_lifecycle,
    )
    if failure == "lookup":
        _retry_failed_startup_lookup(restarted, monkeypatch)
        assert restarted.restore_operation_detail(op).state == "succeeded"
    if failure == "publication":
        assert restarted.resume_switched_restore().state == OperationState.SUCCEEDED
    done = restarted.confirm_restore(actor, **kwargs)
    assert done.state == OperationState.SUCCEEDED
    assert done.operation == pending.operation
    assert restarted.confirm_restore(actor, **kwargs) == done
    assert restarted.detect_startup_mode().pending_acceptance_id == op
    target = service.workspace_root / "incarnation-2/database/property-management.sqlite"
    assert snapshots == ([target] if failure in ("recount", "lookup") else []) + [
        target,
        env["biz_db"],
    ]
    with env["rec_engine"].connect() as db:
        assert db.scalar(text("SELECT source_generation FROM recovery_meta")) == 2
    with env["acc_engine"].connect() as db:
        assert db.scalar(text("SELECT maintenance_operation_id FROM access_meta")) is None
        assert (
            db.scalar(text("SELECT count(*) FROM access_receipts WHERE kind='restore_binding'"))
            == 1
        )
        assert db.scalar(text("SELECT restored_units FROM usage_state")) == 2


@pytest.mark.parametrize("startup_failure", [False, True])
def test_hosted_restore_retries_while_fenced(tmp_path, monkeypatch, startup_failure):
    from threading import Event
    from time import monotonic, sleep
    from app.modules.hosted_access.infrastructure import operator_identity_runtime

    env = _setup_workspace_fixture(tmp_path)
    service = env["service"]
    point_id = service.execute(*_capture_cmd("retry-fenced")).result.point_id
    cookie, csrf = "A" * 43, "C" * 43
    session, _ = _enable_access_and_create_session(
        env["acc_engine"], clock_ms=env["clock"].now, cookie_value=cookie, csrf_value=csrf
    )
    headers = {
        "cookie": f"{IdentityCookiePolicy().operator}={cookie}",
        "origin": SOURCE_ORIGIN,
        "x-epm-csrf": csrf,
    }
    app, binding, signer, cleanup = _build_recovery_test_client(env)
    ready = Event()

    def counter(db):
        if not ready.is_set():
            raise RuntimeError("Policy temporarily unavailable")
        return active_unit_count(db)

    service.unit_counter = counter
    monkeypatch.setattr(operator_identity_runtime, "_RESTORE_RETRY_DELAYS", (0.1, 0.2, 0.4, 0.8))

    def submit(client):
        preview = client.post("/api/hosted/recovery/preview", json={"point_id": point_id}).json()
        grant = _issue_recent_grant(
            central_signer=signer,
            binding=binding,
            session_id=session,
            challenge_id=preview["stepUpChallengeId"],
            request_hash=preview["exactRequestHash"],
            now_ms=env["clock"].now,
        )
        body = dict(
            point_id=point_id,
            preview_id=preview["previewId"],
            idempotency_key="retry-while-fenced",
            recent_auth_grant=grant,
        )
        result = client.post("/api/hosted/recovery/confirm", json=body)
        assert result.status_code == 500 and result.json()["state"] == "needs_attention"
        op = result.json()["operation"]["operation_id"]
        assert client.post("/api/hosted/recovery/confirm", json=body).status_code == 401
        assert client.get(f"/api/hosted/recovery/operations/{op}").status_code == 401
        return op

    try:
        client = TestClient(app, base_url=SOURCE_ORIGIN, headers=headers)
        if startup_failure:
            op = submit(client)
            assert service.resume_switched_restore().state == OperationState.NEEDS_ATTENTION
        with client:
            if not startup_failure:
                op = submit(client)
            with env["acc_engine"].connect() as db:
                assert db.scalar(text("SELECT maintenance_operation_id FROM access_meta")) == op
            ready.set()
            deadline = monotonic() + 5
            while (
                service.restore_operation_detail(op).state != "succeeded" and monotonic() < deadline
            ):
                sleep(0.02)
            assert service.detect_runtime_mode().pending_acceptance_id == op
            with env["rec_engine"].connect() as db:
                assert db.scalar(text("SELECT source_generation FROM recovery_meta")) == 2
            with env["acc_engine"].connect() as db:
                assert db.scalar(text("SELECT maintenance_operation_id FROM access_meta")) is None
                assert (
                    db.scalar(
                        text("SELECT count(*) FROM access_receipts WHERE kind='restore_binding'")
                    )
                    == 1
                )
    finally:
        cleanup()


@pytest.mark.parametrize("operation", [None, "switched"])
def test_restore_retries_stop_after_budget(monkeypatch, operation):
    import asyncio
    from unittest.mock import Mock, call
    from app.modules.hosted_access.infrastructure import operator_identity_runtime as runtime

    recovery = Mock(pending_switch_retry=operation, pending_switch_discovery=operation is None)
    recovery.resume_switched_restore.side_effect = sqlite3.OperationalError("busy")
    waits = []

    async def advance(stop, seconds):
        waits.append(seconds)
        if len(waits) > len(runtime._RESTORE_RETRY_DELAYS) + 1:
            stop.set()

    monkeypatch.setattr(runtime, "_wait_for_stop", advance)
    asyncio.run(runtime._retry_switches(recovery, asyncio.Event()))
    assert waits == [*runtime._RESTORE_RETRY_DELAYS, 1, 1]
    expected = call() if operation is None else call(operation)
    assert recovery.resume_switched_restore.call_args_list == [expected] * len(
        runtime._RESTORE_RETRY_DELAYS
    )


def _retry_failed_startup_lookup(service, monkeypatch):
    import asyncio
    from unittest.mock import patch
    from app.modules.hosted_access.infrastructure import operator_identity_runtime as runtime

    assert service.pending_switch_retry is None
    with (
        patch.object(
            service.recovery_engine, "connect", side_effect=sqlite3.OperationalError("busy")
        ),
        pytest.raises(sqlite3.OperationalError),
    ):
        service.resume_switched_restore()
    assert service.pending_switch_retry is None
    assert service.pending_switch_discovery
    waits = []

    async def advance(stop, seconds):
        waits.append(seconds)
        if len(waits) >= 3:
            stop.set()

    monkeypatch.setattr(runtime, "_wait_for_stop", advance)
    with patch.object(
        service, "resume_switched_restore", wraps=service.resume_switched_restore
    ) as resume:
        asyncio.run(runtime._retry_switches(service, asyncio.Event()))
        resume.assert_called_once_with()
    assert not service.pending_switch_discovery


def test_startup_discovery_stops_after_empty_lookup(tmp_path, monkeypatch):
    service = _setup_workspace_fixture(tmp_path)["service"]
    _retry_failed_startup_lookup(service, monkeypatch)
