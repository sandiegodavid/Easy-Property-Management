"""Focused tests for the local Docker hosted fault & state testing harness."""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

APPLICATION_DIR = Path(__file__).resolve().parents[2]
LOCAL_TEST_DIR = APPLICATION_DIR / "deploy/hosted-mvp/local-test"
if str(LOCAL_TEST_DIR) not in sys.path:
    sys.path.insert(0, str(LOCAL_TEST_DIR))

from app.modules.hosted_access.application.identity_evidence import (  # noqa: E402
    IdentityBinding,
    RecentAuthGrant,
)
from app.modules.hosted_access.infrastructure.handoff_signing import (  # noqa: E402
    IdentitySigner,
    verify_evidence,
)
from app.modules.hosted_access.infrastructure.maintenance_notice import (  # noqa: E402
    is_maintenance_in_progress,
    read_maintenance_notice,
)
from app.modules.hosted_access.infrastructure.source_sessions import digest  # noqa: E402
from app.modules.hosted_access.infrastructure.usage_accounting import UsageSnapshot  # noqa: E402
from app.platform.hosted_contracts.values import WorkspaceScope  # noqa: E402
from app.platform.hosted_schema import initialize_store  # noqa: E402
from app.platform.schema_resources import HostedStore  # noqa: E402
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction  # noqa: E402

import common  # noqa: E402
import local_recovery  # noqa: E402
import operator_server  # noqa: E402
import test_controls  # noqa: E402

HTTP_OK = 200
HTTP_FORBIDDEN = 403
HTTP_BAD_REQUEST = 400
HTTP_UNAUTHORIZED = 401
HTTP_NOT_FOUND = 404
HTTP_BAD_GATEWAY = 502
HTTP_UNAVAILABLE = 503
SMALL_PAGE = 2
TENANT_PAGE = 5
DEFAULT_HOME_PAGE = 60
TWO_POINTS = 2
HIGH_USAGE_BYTES = 93_000_000
MIN_GRANT_LEN = 16


def _build_stub_inner_app(commits: list[dict], seen_queries: list[tuple[str, dict[str, str]]]):
    app = FastAPI()

    @app.get("/api/operator/bootstrap")
    def bootstrap():
        return {
            "contractVersion": 1,
            "state": "ready",
            "canWrite": True,
            "workspaceId": common.WORKSPACE_ID,
            "runtimeEpoch": "epoch-1",
            "preferencesState": "available",
            "preferences": {"appearance": "light"},
        }

    @app.get("/api/operator/changes")
    def changes():
        return {
            "workspaceId": common.WORKSPACE_ID,
            "runtimeEpoch": "epoch-1",
            "sourceRevision": "rev-1",
        }

    @app.put("/api/operator/preferences")
    async def save_preferences(request: Request):
        body = await request.json()
        commits.append(body)
        return {"saved": True, "idempotencyKey": body.get("idempotencyKey"), "count": len(commits)}

    @app.get("/api/hosted/recovery/status")
    def recovery_status():
        return {"mode": "recovery"}

    @app.get("/api/operator/properties")
    @app.get("/api/leases/directory")
    @app.get("/api/maintenance-issues")
    @app.get("/api/operator/home/items")
    @app.get("/api/operator/search")
    @app.get("/api/leases/{lease_id}/operating-notes")
    def list_endpoint(request: Request):
        params = dict(request.query_params)
        seen_queries.append((request.url.path, params))
        limit = int(params.get("limit") or params.get("pageSize") or "50")
        return JSONResponse({"items": list(range(limit)), "nextCursor": "cursor-2"})

    return app


def _make_bridge(tmp_path: Path, monkeypatch, *, enabled: bool = True):
    monkeypatch.setenv("EPM_LOCAL_TEST_CONTROLS", "1" if enabled else "0")
    monkeypatch.setenv("EPM_LOCAL_AUTO_LOGIN", "0")
    commits: list[dict] = []
    seen_queries: list[tuple[str, dict[str, str]]] = []
    inner = _build_stub_inner_app(commits, seen_queries)
    clock_ms = [1_750_000_000_000]
    maintenance_path = tmp_path / "maintenance-notice.json"
    controls = test_controls.LocalTestController(
        maintenance_path=maintenance_path,
        clock=lambda: clock_ms[0],
        mint_step_up=lambda cookie, cid, rhash: (
            (_ for _ in ()).throw(PermissionError("Active session required."))
            if not cookie
            else ("signed-grant-token-1234567890", cid or "challenge-1")
        ),
    )
    hooks = common.LocalSessionHooks(
        component="operator",
        canonical_origin=common.OPERATOR_ORIGIN,
        cookie_name="__Host-epm_operator",
        mint_session=lambda: ("tok-" + "a" * 39, 3600),
    )
    bridge = common.LocalBrowserBridge(inner, hooks, test_controls=controls)
    client = TestClient(
        bridge,
        base_url=f"http://{common.LOCAL_OPERATOR_HOST}",
        headers={"Origin": f"http://{common.LOCAL_OPERATOR_HOST}"},
    )
    return client, controls, maintenance_path, clock_ms, commits, seen_queries


def test_controls_fail_closed_when_disabled(tmp_path: Path, monkeypatch):
    client, *_ = _make_bridge(tmp_path, monkeypatch, enabled=False)
    assert client.get("/__local__/test/state").status_code == HTTP_NOT_FOUND
    assert (
        client.post("/__local__/test/state", json={"recoveryMode": True}).status_code
        == HTTP_NOT_FOUND
    )
    assert client.get("/__local__/step-up").status_code == HTTP_NOT_FOUND


def test_invalid_inputs_rejected_without_mutating_state(tmp_path: Path, monkeypatch):
    client, *_ = _make_bridge(tmp_path, monkeypatch, enabled=True)
    assert (
        client.post("/__local__/test/state", json={"workspaceGateState": "bogus"}).status_code
        == HTTP_BAD_REQUEST
    )
    assert (
        client.post(
            "/__local__/test/state", json={"pageSizeOverrides": {"/not-api": TENANT_PAGE}}
        ).status_code
        == HTTP_BAD_REQUEST
    )
    assert (
        client.post(
            "/__local__/test/state", json={"pageSizeOverrides": {"/api/operator/properties": 0}}
        ).status_code
        == HTTP_BAD_REQUEST
    )
    assert (
        client.post(
            "/__local__/test/faults",
            json={"method": "BOGUS", "path": "/api/operator/bootstrap", "mode": "status"},
        ).status_code
        == HTTP_BAD_REQUEST
    )
    assert client.get("/__local__/step-up").status_code == HTTP_UNAUTHORIZED
    state = client.get("/__local__/test/state").json()
    assert state["workspaceGateState"] == "ready"
    assert state["pageSizeOverrides"] == {}
    assert state["faultRules"] == []


def test_g07_g10_g11_and_reset_flows(tmp_path: Path, monkeypatch):
    client, _, maintenance_path, clock_ms, _, _ = _make_bridge(tmp_path, monkeypatch)

    # G-07 non-ready gate + G-11 read-only & unavailable preferences
    assert (
        client.post(
            "/__local__/test/state",
            json={"workspaceGateState": "workspace_busy", "preferencesUnavailable": True},
        ).status_code
        == HTTP_OK
    )
    boot = client.get("/api/operator/bootstrap").json()
    assert boot["state"] == "busy"
    assert boot["reasonCode"] == "workspace_busy"
    assert boot["canWrite"] is False
    assert boot["preferencesState"] == "unavailable"
    assert boot["preferences"] is None

    # G-07 recovery_mode blocks business APIs with 503 while keeping recovery routes open
    assert client.post("/__local__/test/state", json={"recoveryMode": True}).status_code == HTTP_OK
    blocked = client.get("/api/operator/bootstrap")
    assert blocked.status_code == HTTP_UNAVAILABLE
    assert blocked.json()["code"] == "recovery_mode_active"
    assert client.get("/api/hosted/recovery/status").status_code == HTTP_OK

    # G-10 maintenance notice (announced -> in_progress -> clear)
    assert (
        client.post("/__local__/test/maintenance", json={"state": "announced"}).status_code
        == HTTP_OK
    )
    assert is_maintenance_in_progress(maintenance_path, clock=lambda: clock_ms[0]) is False
    announced_notice = read_maintenance_notice(maintenance_path, clock=lambda: clock_ms[0])
    assert announced_notice.state == "ready"
    assert announced_notice.data is not None
    assert announced_notice.data.message == "Scheduled local test maintenance window."

    assert (
        client.post("/__local__/test/maintenance", json={"state": "in_progress"}).status_code
        == HTTP_OK
    )
    assert is_maintenance_in_progress(maintenance_path, clock=lambda: clock_ms[0]) is True

    # G-10 runtimeEpoch bump
    assert client.post("/__local__/test/reset").status_code == HTTP_OK
    assert not maintenance_path.exists()
    assert (
        client.post("/__local__/test/state", json={"bumpRuntimeEpoch": True}).status_code == HTTP_OK
    )
    assert client.get("/api/operator/changes").json()["runtimeEpoch"] == "epoch-1-bump-1"

    # Idempotent reset restores normal ready state
    assert client.post("/__local__/test/reset").status_code == HTTP_OK
    assert client.post("/__local__/test/reset").status_code == HTTP_OK
    restored = client.get("/api/operator/bootstrap").json()
    assert restored["state"] == "ready"
    assert restored["canWrite"] is True
    assert restored["preferencesState"] == "available"


def test_s01_drop_after_commit_and_one_shot_fault(tmp_path: Path, monkeypatch):
    client, _, _, _, commits, _ = _make_bridge(tmp_path, monkeypatch)
    assert (
        client.post(
            "/__local__/test/faults",
            json={
                "method": "PUT",
                "path": "/api/operator/preferences",
                "mode": "drop_after_commit",
                "once": True,
            },
        ).status_code
        == HTTP_OK
    )
    first = client.put("/api/operator/preferences", json={"idempotencyKey": "idem-1"})
    assert first.status_code == HTTP_BAD_GATEWAY
    assert first.json()["code"] == "local_test_dropped_after_commit"
    # Inner app received and committed the first request!
    assert len(commits) == 1
    assert commits[0]["idempotencyKey"] == "idem-1"

    # Second attempt (Retry save) passes through because the fault was one-shot.
    second = client.put("/api/operator/preferences", json={"idempotencyKey": "idem-1"})
    assert second.status_code == HTTP_OK
    assert second.json()["idempotencyKey"] == "idem-1"


def test_path_and_query_scoped_page_size_overrides(tmp_path: Path, monkeypatch):
    client, _, _, _, _, _seen_queries = _make_bridge(tmp_path, monkeypatch)
    overrides = {
        "/api/operator/properties": SMALL_PAGE,
        "/api/leases/directory": SMALL_PAGE,
        "/api/maintenance-issues": SMALL_PAGE,
        "/api/leases/*/operating-notes": SMALL_PAGE,
        "/api/operator/home/items?collection=needs_action": TENANT_PAGE,
        "/api/operator/search?group=tenants": TENANT_PAGE,
    }
    assert (
        client.post("/__local__/test/state", json={"pageSizeOverrides": overrides}).status_code
        == HTTP_OK
    )

    assert len(client.get("/api/operator/properties?limit=100").json()["items"]) == SMALL_PAGE
    assert len(client.get("/api/leases/directory?pageSize=25").json()["items"]) == SMALL_PAGE
    assert len(client.get("/api/maintenance-issues?pageSize=25").json()["items"]) == SMALL_PAGE
    assert (
        len(client.get("/api/leases/lease-1/operating-notes?limit=20").json()["items"])
        == SMALL_PAGE
    )
    assert (
        len(client.get("/api/operator/home/items?collection=needs_action&limit=60").json()["items"])
        == TENANT_PAGE
    )
    # Non-matching collection must NOT be clamped
    assert (
        len(client.get("/api/operator/home/items?collection=waiting&limit=60").json()["items"])
        == DEFAULT_HOME_PAGE
    )
    assert (
        len(client.get("/api/operator/search?group=tenants&q=a&limit=20").json()["items"])
        == TENANT_PAGE
    )

    state = client.get("/__local__/test/state").json()
    for key in overrides:
        assert state["pageSizeTriggered"][key] == 1


def _seed_local_recovery_fixture(tmp_path: Path):
    control = tmp_path / "control"
    workspace = tmp_path / "workspace"
    scratch = tmp_path / "scratch"
    for d in (control, workspace, scratch):
        d.mkdir(parents=True)
    os.chmod(control, 0o700)

    biz_engine = create_sqlite_engine(workspace / "property-management.sqlite")
    with immediate_transaction(biz_engine) as conn:
        conn.execute(text("CREATE TABLE sample (id INTEGER PRIMARY KEY, val TEXT)"))
        conn.execute(text("INSERT INTO sample VALUES (1, 'hello')"))
    biz_engine.dispose()

    acc_db = control / "hosted-access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, acc_db, application_directory=APPLICATION_DIR)
    acc_engine = create_sqlite_engine(acc_db)
    cookie_val = "session-cookie-value-1234567890"
    now = common.now_ms()
    with immediate_transaction(acc_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO access_meta ("
                "id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
                "issuer, subject, email_key, effective_access, access_epoch, session_generation, "
                "not_before, effective_policy_id, plan_code, policy_version, max_units, "
                "max_members, storage_mode, usable_bytes, subscription_lifecycle, "
                "subscription_effective_at, subscription_expires_at, policy_revision, "
                "maintenance_operation_id, restore_generation, revision"
                ") VALUES ("
                "1, :dep, :op, :ws, :bind, 1, :issuer, NULL, :email, 'disabled', 1, 1, :now, "
                ":pol, 'pilot', 1, NULL, 1, 'unmetered_fair_use', NULL, 'active', :now, NULL, "
                "1, NULL, 1, 1)"
            ),
            {
                "dep": common.DEPLOYMENT_ID,
                "op": common.OPERATOR_ID,
                "ws": common.WORKSPACE_ID,
                "bind": common.BINDING_ID,
                "issuer": common.REALM_ALIAS,
                "email": common.OPERATOR_EMAIL,
                "now": now,
                "pol": str(uuid4()),
            },
        )
        conn.execute(
            text(
                "UPDATE access_meta SET subject = :sub, effective_access = 'enabled', "
                "revision = 2 WHERE id = 1"
            ),
            {"sub": common.OPERATOR_SUBJECT},
        )
        conn.execute(
            text(
                "INSERT INTO workspace_members ("
                "member_id, operator_id, issuer, subject, email_key, display_name, "
                "role, status, session_generation, invited_by_member_id, joined_at, "
                "removed_at, removed_by_member_id, revision"
                ") VALUES ("
                ":op, :op, :issuer, :sub, :email, 'Workspace Primary', "
                "'primary', 'active', 1, NULL, :now, NULL, NULL, 1)"
            ),
            {
                "op": common.OPERATOR_ID,
                "issuer": common.REALM_ALIAS,
                "sub": common.OPERATOR_SUBJECT,
                "email": common.OPERATOR_EMAIL,
                "now": now,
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
                ":shash, :chash, :mid, 1, :sub, :hid, 1, 1, :now, :exp, :exp, :now, NULL, "
                ":sid, :msid, 1, :exp, :exp, 0, 'Local Test', NULL)"
            ),
            {
                "shash": digest(cookie_val),
                "chash": digest("csrf-token"),
                "mid": common.OPERATOR_ID,
                "sub": common.OPERATOR_SUBJECT,
                "hid": str(uuid4()),
                "now": now,
                "exp": now + 3_600_000,
                "sid": str(uuid4()),
                "msid": str(uuid4()),
            },
        )
    return control, workspace, scratch, acc_engine, cookie_val, now


def test_local_recovery_service_capture_overrides_and_step_up(tmp_path: Path):
    control, workspace, scratch, acc_engine, cookie_val, now = _seed_local_recovery_fixture(
        tmp_path
    )

    service, rec_engine = local_recovery.build_local_recovery_service(
        control_root=control,
        workspace_root=workspace,
        scratch_root=scratch,
        access_engine=acc_engine,
        application_dir=APPLICATION_DIR,
    )
    try:
        captured = local_recovery.capture_local_backup(service, rec_engine, {})
        assert captured["action"] == "capture"
        incompat = local_recovery.capture_local_backup(
            service, rec_engine, {"incompatibleSchema": True}
        )
        assert incompat["schemaRevision"] == "99999999_9999"
        assert local_recovery.read_catalog_summary(rec_engine)["count"] == TWO_POINTS

        cleared = local_recovery.capture_local_backup(
            service, rec_engine, {"clearCatalog": True}, application_dir=APPLICATION_DIR
        )
        assert cleared["deletedPoints"] == TWO_POINTS
        assert local_recovery.read_catalog_summary(rec_engine)["count"] == 0

        # Storage & protection overrides
        base_usage = UsageSnapshot(
            usable_bytes=100_000_000,
            committed_db_bytes=1_000_000,
            retained_file_bytes=500_000,
            reserved_bytes=0,
            observed_at=now,
            business_revision="1",
            measurement_version="v1",
            revision=1,
        )
        high_usage = local_recovery.apply_storage_override(base_usage, {"usedPercent": 93})
        assert high_usage is not None
        assert high_usage.used_bytes == HIGH_USAGE_BYTES

        degraded = local_recovery.apply_protection_override(
            service.protection_section, {"status": "degraded"}
        )
        assert degraded.state == "ready"
        assert degraded.data is not None and degraded.data.status == "degraded"
        unavail = local_recovery.apply_protection_override(
            service.protection_section, {"status": "unavailable"}
        )
        assert unavail.state == "unavailable"

        # Step-up grant signing
        binding = IdentityBinding(
            deployment_id=common.DEPLOYMENT_ID,
            scope=WorkspaceScope(operator_id=common.OPERATOR_ID, workspace_id=common.WORKSPACE_ID),
            binding_id=common.BINDING_ID,
            access_epoch=1,
            resource_generation=1,
            assignment_revision=1,
            registered_origin_id="00000000-0000-4000-8000-000000009007",
            target_origin=common.OPERATOR_ORIGIN,
            issuer=common.REALM_ALIAS,
            subject=common.OPERATOR_SUBJECT,
        )
        central_key = Ed25519PrivateKey.generate()
        central_signer = IdentitySigner(local_recovery.LOCAL_CENTRAL_KEY_ID, central_key)
        ctx = local_recovery.StepUpContext(
            access_engine=acc_engine,
            rec_engine=rec_engine,
            binding=binding,
            central_signer=central_signer,
        )
        challenge_id = str(uuid4())
        grant, resolved = local_recovery.mint_local_step_up_grant(
            ctx,
            cookie_val=cookie_val,
            challenge_id=challenge_id,
            request_hash="a" * 64,
        )
        assert len(grant) >= MIN_GRANT_LEN
        assert resolved == challenge_id

        # Step-up grant signing resolving request_hash from main.source_recent_challenges
        stored_challenge_id = str(uuid4())
        with immediate_transaction(acc_engine) as conn:
            session_row = (
                conn.execute(
                    text(
                        "SELECT session_id, managed_session_id FROM access_sessions "
                        "WHERE revoked_at IS NULL LIMIT 1"
                    )
                )
                .mappings()
                .one()
            )
            sid = str(session_row["session_id"])
            existing_managed_sid = str(session_row["managed_session_id"])
            conn.execute(
                text(
                    "INSERT INTO main.source_recent_challenges "
                    "(challenge_id, session_id, request_hash, created_at, expires_at) "
                    "VALUES (:cid, :sid, :rhash, :now, :exp)"
                ),
                {
                    "cid": stored_challenge_id,
                    "sid": sid,
                    "rhash": "b" * 64,
                    "now": now,
                    "exp": now + 300_000,
                },
            )
        grant_from_db, resolved_from_db = local_recovery.mint_local_step_up_grant(
            ctx,
            cookie_val=cookie_val,
            challenge_id=stored_challenge_id,
            request_hash=None,
        )
        assert len(grant_from_db) >= MIN_GRANT_LEN
        assert resolved_from_db == stored_challenge_id
        verified = verify_evidence(
            SecretStr(grant_from_db),
            RecentAuthGrant,
            lambda *_args: central_key.public_key(),
            now=local_recovery.now_ms(),
        )
        assert verified.operation_id == stored_challenge_id
        assert verified.session_id == sid
        assert verified.request_hash == "b" * 64
        assert verified.managed.managed_session_id != existing_managed_sid
    finally:
        rec_engine.dispose()
        acc_engine.dispose()


def test_resolve_local_binding_tracks_post_restore_access_epoch(tmp_path: Path):
    control, workspace, scratch, acc_engine, cookie_val, _now = _seed_local_recovery_fixture(
        tmp_path
    )
    _service, rec_engine = local_recovery.build_local_recovery_service(
        control_root=control,
        workspace_root=workspace,
        scratch_root=scratch,
        access_engine=acc_engine,
        application_dir=APPLICATION_DIR,
    )
    try:
        binding = IdentityBinding(
            deployment_id=common.DEPLOYMENT_ID,
            scope=WorkspaceScope(operator_id=common.OPERATOR_ID, workspace_id=common.WORKSPACE_ID),
            binding_id=common.BINDING_ID,
            access_epoch=1,
            resource_generation=1,
            assignment_revision=1,
            registered_origin_id="00000000-0000-4000-8000-000000009007",
            target_origin=common.OPERATOR_ORIGIN,
            issuer=common.REALM_ALIAS,
            subject=common.OPERATOR_SUBJECT,
        )
        central_key = Ed25519PrivateKey.generate()
        ctx = local_recovery.StepUpContext(
            access_engine=acc_engine,
            rec_engine=rec_engine,
            binding=binding,
            central_signer=IdentitySigner(local_recovery.LOCAL_CENTRAL_KEY_ID, central_key),
        )
        with immediate_transaction(acc_engine) as conn:
            conn.execute(
                text(
                    "UPDATE main.access_meta SET access_epoch = access_epoch + 1, "
                    "revision = revision + 1 WHERE id = 1"
                )
            )
        updated_binding = local_recovery.resolve_local_binding(acc_engine, binding)
        assert updated_binding.access_epoch == TWO_POINTS
        post_restore_grant, _ = local_recovery.mint_local_step_up_grant(
            ctx,
            cookie_val=cookie_val,
            challenge_id=str(uuid4()),
            request_hash="c" * 64,
        )
        verified_post_restore = verify_evidence(
            SecretStr(post_restore_grant),
            RecentAuthGrant,
            lambda *_args: central_key.public_key(),
            now=local_recovery.now_ms(),
        )
        assert verified_post_restore.binding.access_epoch == TWO_POINTS
    finally:
        rec_engine.dispose()
        acc_engine.dispose()


def test_reloadable_operator_app_switches_incarnation_on_restore(tmp_path: Path):
    control, workspace, scratch, acc_engine, _cookie_val, _now = _seed_local_recovery_fixture(
        tmp_path
    )
    _service, rec_engine = local_recovery.build_local_recovery_service(
        control_root=control,
        workspace_root=workspace,
        scratch_root=scratch,
        access_engine=acc_engine,
        application_dir=APPLICATION_DIR,
    )
    ws_config = control / "workspace-config.json"
    incarnation2 = tmp_path / "incarnation-2"
    incarnation2.mkdir(parents=True, exist_ok=True)
    events: list[str] = []

    class _DummyResource:
        def __init__(self, label: str) -> None:
            self.label = label

        def dispose(self) -> None:
            events.append(f"dispose:{self.label}")

        def close(self) -> None:
            events.append(f"close:{self.label}")

    def _build_app(active_dir: Path):
        name = active_dir.name

        @asynccontextmanager
        async def _lifespan(_app: FastAPI):
            events.append(f"startup:{name}")
            yield
            events.append(f"shutdown:{name}")

        app = FastAPI(lifespan=_lifespan)

        @app.get("/active")
        def _active():
            return {"active": name}

        return app, _DummyResource(name), _DummyResource(name)

    try:
        reloadable = operator_server._ReloadableOperatorApp(
            rec_engine=rec_engine,
            data_dir=tmp_path,
            ws_config=ws_config,
            initial_ref=local_recovery.read_active_business_ref(rec_engine),
            build_app=_build_app,
        )
        with TestClient(reloadable) as client:
            assert client.get("/active").json() == {"active": "workspace"}
            assert json.loads(ws_config.read_text())["localWorkspacePath"] == str(
                workspace.resolve()
            )
            with immediate_transaction(rec_engine) as conn:
                conn.execute(
                    text(
                        "UPDATE recovery_meta SET active_business_ref = 'incarnation-2', "
                        "revision = revision + 1 WHERE id = 1"
                    )
                )
            assert client.get("/active").json() == {"active": "incarnation-2"}
            assert json.loads(ws_config.read_text())["localWorkspacePath"] == str(
                incarnation2.resolve()
            )
        assert events == [
            "startup:workspace",
            "shutdown:workspace",
            "dispose:workspace",
            "close:workspace",
            "startup:incarnation-2",
            "shutdown:incarnation-2",
            "dispose:incarnation-2",
            "close:incarnation-2",
        ]
    finally:
        rec_engine.dispose()
        acc_engine.dispose()


def test_local_browser_bridge_validates_host_and_origin_before_translation(tmp_path, monkeypatch):
    client, *_ = _make_bridge(tmp_path, monkeypatch, enabled=False)
    raw = TestClient(client.app, base_url=f"http://{common.LOCAL_OPERATOR_HOST}")
    # Originless GET with matching Host is allowed.
    assert raw.get("/api/operator/changes").status_code == HTTP_OK
    # Forged Host is rejected.
    assert (
        raw.get("/api/operator/changes", headers={"Host": "evil.example"}).status_code
        == HTTP_FORBIDDEN
    )
    # Cross-origin GET is rejected.
    assert (
        raw.get("/api/operator/changes", headers={"Origin": "http://localhost:18801"}).status_code
        == HTTP_FORBIDDEN
    )
    # Originless mutation is rejected.
    assert raw.put("/api/operator/preferences", json={"a": 1}).status_code == HTTP_FORBIDDEN
    # Cross-origin mutation is rejected.
    assert (
        raw.put(
            "/api/operator/preferences", json={"a": 1}, headers={"Origin": "http://evil.example"}
        ).status_code
        == HTTP_FORBIDDEN
    )
    # Matching Origin mutation is allowed.
    assert (
        raw.put(
            "/api/operator/preferences",
            json={"a": 1},
            headers={"Origin": f"http://{common.LOCAL_OPERATOR_HOST}"},
        ).status_code
        == HTTP_OK
    )
