"""H04.5 hosted business composition: FreeStorageAdmission, Settings, and 2-device workflows."""

from __future__ import annotations

from contextlib import contextmanager
import json
import shutil
import socket
import tempfile
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.bootstrap.api import create_app
from app.modules.finance.application.late_fee_ports import NightlyAssessmentAttempt
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.managed_business import ManagedBusinessInputs
from app.modules.hosted_access.api.middleware import BUSINESS_ROOTS, FORBIDDEN_PREFIXES
from app.modules.hosted_access.api.operator_settings import SETTINGS_ROUTE
from app.modules.hosted_access.application.identity_evidence import (
    IdentityBinding,
    ManagedObservation,
    SessionObservationGrant,
)
from app.modules.hosted_access.application.managed_provider import ProviderUnavailable
from app.modules.hosted_access.domain.models import HostedAccessError
from app.modules.hosted_access.infrastructure.free_storage_admission import (
    FreeStorageAdmission,
    PhysicalQuotaHeadroom,
)
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.operator_entry import (
    protected_workspace,
    write_runtime_workspace_config,
)
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import UNMETERED_USABLE_BYTES
from app.modules.hosted_access.infrastructure.source_sessions import observation_hash
from app.bootstrap.subscription import subscription_reader
from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import InitializationResult, initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

APPLICATION = Path(__file__).resolve().parents[6]
DEPLOYMENT_ID = "00000000-0000-4000-8000-000000000401"
OPERATOR_ID = "00000000-0000-4000-8000-000000000402"
WORKSPACE_ID = "00000000-0000-4000-8000-000000000403"
BINDING_ID = "00000000-0000-4000-8000-000000000404"
ORIGIN_ID = "00000000-0000-4000-8000-000000000405"
POLICY_ID = "00000000-0000-4000-8000-000000000406"
ISSUER = "firebase:pilot0"
SUBJECT = "operator-uid-1"
EMAIL_KEY = f"{ISSUER}:pilot@example.invalid"
ORIGIN = "https://oak.epmdemo.xyz"
CENTRAL_ORIGIN = "https://login.epmdemo.xyz"
NOW = 3_000_000
MIB = 1024 * 1024
HTTP_OK = 200
HTTP_CREATED = 201
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_CONFLICT = 409
HTTP_SERVICE_UNAVAILABLE = 503
HTTP_INSUFFICIENT_STORAGE = 507
CRASH_RESERVE_BYTES = 100_000
COOKIE_A = "A" * 43
CSRF_A = "a" * 43
COOKIE_B = "B" * 43
CSRF_B = "b" * 43


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _healthy_headroom() -> PhysicalQuotaHeadroom:
    return PhysicalQuotaHeadroom(
        workspace_available_bytes=64 * MIB,
        workspace_available_inodes=2048,
        control_available_bytes=8 * MIB,
        control_available_inodes=512,
        scratch_available_bytes=32 * MIB,
        scratch_available_inodes=512,
    )


def _insert_session(conn, *, cookie: str, csrf: str, label: str) -> str:
    session_id = str(uuid4())
    conn.execute(
        text(
            "INSERT INTO main.access_sessions ("
            "session_hash, csrf_hash, member_id, member_session_generation, "
            "actor_subject, handoff_id, generation, access_epoch, "
            "issued_at, expires_at, managed_valid_until, last_seen_at, revoked_at, "
            "session_id, managed_session_id, managed_observation_revision, "
            "revocation_valid_until, remembered_until, remembered, display_label, "
            "renewed_from_session_id"
            ") VALUES ("
            ":sh, :ch, :mid, 1, :sub, :hid, 1, 1, "
            ":now, :exp, :exp, :now, NULL, "
            ":sid, :msid, 1, :exp, :exp, 0, :label, NULL"
            ")"
        ),
        {
            "sh": _digest(cookie),
            "ch": _digest(csrf),
            "mid": OPERATOR_ID,
            "sub": SUBJECT,
            "hid": str(uuid4()),
            "now": NOW - 1000,
            "exp": NOW + 3_600_000,
            "sid": session_id,
            "msid": str(uuid4()),
            "label": label,
        },
    )
    return session_id


@pytest.fixture
def hosted_app(tmp_path):
    root = tmp_path.resolve()
    workspace_dir = root / "workspace"
    control_dir = root / "control"
    socket_dir = Path(tempfile.mkdtemp(dir="/tmp", prefix="epm"))
    for directory in (workspace_dir, control_dir):
        directory.mkdir(mode=0o700)

    config_path = control_dir / "workspace.json"
    config_path.write_text(
        json.dumps(
            {
                "localWorkspacePath": str(workspace_dir),
                "feedbackFormUrl": "https://docs.google.com/forms/d/e/1FAIpQLScFeedbackFormId/viewform",
                "inviteRequestUrl": "https://docs.google.com/forms/d/e/1FAIpQLScInviteFormId/viewform",
            }
        ),
        encoding="utf-8",
    )
    ws_service = WorkspaceService(
        LocalConfig(config_path=config_path, workspace_path=workspace_dir)
    )
    initialized = ws_service.initialize()
    workspace_id = initialized.workspace_id

    access_path = control_dir / "access.sqlite"
    assert (
        initialize_store(HostedStore.HOSTED_ACCESS, access_path, application_directory=APPLICATION)
        == InitializationResult.INITIALIZED
    )
    access_engine = create_sqlite_engine(access_path)
    business_engine = create_sqlite_engine(ws_service.paths.database)

    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.access_meta ("
                "id, deployment_id, operator_id, workspace_id, binding_id, "
                "resource_generation, issuer, subject, email_key, effective_access, "
                "access_epoch, session_generation, not_before, effective_policy_id, "
                "plan_code, policy_version, max_units, max_members, storage_mode, usable_bytes, "
                "subscription_lifecycle, subscription_effective_at, subscription_expires_at, "
                "policy_revision, maintenance_operation_id, restore_generation, revision"
                ") VALUES ("
                "1, :dep, :op, :ws, :bind, 1, :issuer, NULL, :email, 'disabled', "
                "1, 1, :now, :policy, 'pilot', 1, NULL, 1, 'unmetered_fair_use', :usable, "
                "'active', :now, NULL, 1, NULL, 1, 1"
                ")"
            ),
            {
                "dep": DEPLOYMENT_ID,
                "op": OPERATOR_ID,
                "ws": workspace_id,
                "bind": BINDING_ID,
                "issuer": ISSUER,
                "email": EMAIL_KEY,
                "now": NOW - 10_000,
                "policy": POLICY_ID,
                "usable": UNMETERED_USABLE_BYTES,
            },
        )
        from app.modules.hosted_access.infrastructure.schema_store import record_initial_binding

        record_initial_binding(conn)
        conn.execute(
            text(
                "UPDATE main.access_meta SET subject = :sub, effective_access = 'enabled', "
                "revision = 2 WHERE id = 1"
            ),
            {"sub": SUBJECT},
        )
        conn.execute(
            text(
                "INSERT INTO main.workspace_members ("
                "member_id, operator_id, issuer, subject, email_key, display_name, "
                "role, status, session_generation, invited_by_member_id, joined_at, "
                "removed_at, removed_by_member_id, revision"
                ") VALUES ("
                ":op, :op, :issuer, :sub, :email, 'Workspace Primary', "
                "'primary', 'active', 1, NULL, :now, NULL, NULL, 1"
                ")"
            ),
            {
                "op": OPERATOR_ID,
                "issuer": ISSUER,
                "sub": SUBJECT,
                "email": EMAIL_KEY,
                "now": NOW - 10_000,
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.usage_state ("
                "id, business_revision, committed_db_bytes, retained_file_bytes, "
                "observed_at, measurement_version, revision"
                ") VALUES (1, 'initial', 0, 0, :now, 'logical-v1', 1)"
            ),
            {"now": NOW - 5_000},
        )
        _insert_session(conn, cookie=COOKIE_A, csrf=CSRF_A, label="Laptop A")
        _insert_session(conn, cookie=COOKIE_B, csrf=CSRF_B, label="Tablet B")

    clock = [NOW]
    state = {"ready": True, "headroom": _healthy_headroom()}
    usage_store = UsageAccountingStore(access_engine, business_engine, clock=lambda: clock[0])
    usage_store.refresh_usage_state()
    admission = FreeStorageAdmission(usage_store, physical_headroom=lambda: state["headroom"])

    binding = IdentityBinding(
        deployment_id=DEPLOYMENT_ID,
        scope=WorkspaceScope(operator_id=OPERATOR_ID, workspace_id=workspace_id),
        binding_id=BINDING_ID,
        resource_generation=1,
        assignment_revision=1,
        access_epoch=1,
        registered_origin_id=ORIGIN_ID,
        issuer=ISSUER,
        subject=SUBJECT,
        target_origin=ORIGIN,
    )
    key = Ed25519PrivateKey.generate()
    central_key = Ed25519PrivateKey.generate()
    central = SimpleNamespace()
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(socket_dir / "source.sock"))
    app = create_app(
        config_path,
        operator_identity_inputs=OperatorIdentityInputs(
            engine=access_engine,
            binding=lambda: binding,
            signer=IdentitySigner("source-key-1", key),
            central_key=lambda *_args: central_key.public_key(),
            central=central,
            clock=lambda: clock[0],
            listener=listener,
            relay_uid=1000,
            source_origin=ORIGIN,
            central_origin=CENTRAL_ORIGIN,
            support_contact="support@epmdemo.xyz",
            business=ManagedBusinessInputs(
                readiness=lambda: state["ready"],
                maintenance_active=lambda: state.get("maintenance", False),
                storage=admission,
                files=True,
            ),
            subscription_reader=subscription_reader(usage_store),
            usage_reader=usage_store.read_usage,
            nightly_assessment_reader=lambda: NightlyAssessmentAttempt(
                datetime(2026, 11, 29, tzinfo=UTC), datetime(2026, 11, 29, tzinfo=UTC), "timed_out"
            ),
        ),
    )
    try:
        yield {
            "app": app,
            "state": state,
            "usage": usage_store,
            "admission": admission,
            "access_engine": access_engine,
            "business_engine": business_engine,
            "binding": binding,
            "central": central,
            "central_signer": IdentitySigner("central-key-1", central_key),
        }
    finally:
        listener.close()
        shutil.rmtree(socket_dir, ignore_errors=True)
        access_engine.dispose()
        business_engine.dispose()


def _headers(cookie: str, csrf: str) -> dict[str, str]:
    name = IdentityCookiePolicy().operator
    return {"Cookie": f"{name}={cookie}", "Origin": ORIGIN, "X-EPM-CSRF": csrf}


def test_reporting_first_read_renews_expired_observation_and_fails_closed(hosted_app):
    engine = hosted_app["access_engine"]
    with immediate_transaction(engine) as conn:
        conn.execute(
            text("UPDATE main.access_sessions SET revocation_valid_until=:now"),
            {"now": NOW},
        )
    signer = hosted_app["central_signer"]
    binding = hosted_app["binding"]
    refreshed = []

    def observe(request_binding, session_id, managed_id):
        assert request_binding == binding
        refreshed.append(session_id)
        return signer.sign(
            SessionObservationGrant(
                key_id=signer.key_id,
                binding=binding,
                operation_id=str(uuid4()),
                request_hash=observation_hash(session_id, managed_id),
                nonce_hash=_digest(str(uuid4())),
                issued_at=NOW,
                expires_at=NOW + 30_000,
                managed=ManagedObservation(
                    managed_session_id=managed_id,
                    revision=2,
                    issuer=ISSUER,
                    subject=SUBJECT,
                    method="google",
                    purpose="operator",
                    operator_id=OPERATOR_ID,
                    email_verified=True,
                    authenticated_at=NOW - 1000,
                    mfa_verified_at=None,
                    issued_at=NOW - 1000,
                    provider_valid_until=NOW + 3_600_000,
                    remembered_until=NOW + 3_600_000,
                    checked_at=NOW,
                    valid_until=NOW + 60_000,
                    revoked=False,
                ),
            )
        )

    def unavailable(*_):
        raise ProviderUnavailable()

    central = hosted_app["central"]
    central.refresh_status = observe
    report = "/api/money/properties?fromOn=2026-12-01&throughOn=2026-12-01&propertyState=all"
    first = _headers(COOKIE_A, CSRF_A)
    second = _headers(COOKIE_B, CSRF_B)
    with TestClient(hosted_app["app"], base_url=ORIGIN) as client:
        assert client.get(report, headers=first).status_code == HTTP_OK
        session = hosted_app["app"].state.hosted_source_sessions.authorize(COOKIE_A)
        assert refreshed == [session.session_id]
        assert session.revocation_valid_until == NOW + 60_000
        assert client.get(report, headers=first).status_code == HTTP_OK
        assert refreshed == [session.session_id]
        blocked_write = client.post("/api/parties", json={}, headers=second)
        assert blocked_write.status_code == HTTP_SERVICE_UNAVAILABLE
        assert refreshed == [session.session_id]
        central.refresh_status = unavailable
        blocked_read = client.get(report, headers=second)
        assert blocked_read.status_code == HTTP_SERVICE_UNAVAILABLE
        assert blocked_read.json()["detail"]["code"] == "hosted_session_unavailable"


def test_nightly_assessment_status_requires_own_hosted_session(hosted_app):
    with TestClient(hosted_app["app"], base_url=ORIGIN) as client:
        url = "/api/late-fees/nightly-status"
        missing = client.get(url)
        assert missing.json()["detail"]["code"] == "hosted_session_required"
        response = client.get(url, headers=_headers(COOKIE_A, CSRF_A))
        assert response.status_code == HTTP_OK
        assert response.json() == {
            "attempt": {
                "outcome": "timed_out",
                "cutoff": "2026-11-29T00:00:00Z",
                "completedAt": "2026-11-29T00:00:00Z",
            }
        }


def test_product_feedback_and_invite_links_require_hosted_session(hosted_app):
    feedback_url = "https://docs.google.com/forms/d/e/1FAIpQLScFeedbackFormId/viewform"
    invite_url = "https://docs.google.com/forms/d/e/1FAIpQLScInviteFormId/viewform"
    path = "/api/operator/feedback"
    with TestClient(hosted_app["app"], base_url=ORIGIN) as client:
        assert client.get(path).status_code == HTTP_UNAUTHORIZED
        assert client.get(path, headers=_headers(COOKIE_A, CSRF_A)).json() == {
            "feedbackFormUrl": feedback_url,
            "inviteRequestUrl": invite_url,
        }


def test_capacity_preview_requires_session_and_uses_live_pilot(hosted_app):
    path = "/api/portfolio/unit-capacity?delta=101"
    with TestClient(hosted_app["app"], base_url=ORIGIN) as client:
        assert client.get(path).status_code == HTTP_UNAUTHORIZED
        response = client.get(path, headers=_headers(COOKIE_A, CSRF_A))
        assert response.status_code == HTTP_OK, response.text
        assert response.json()["limit"] is None
        assert response.json()["resulting"] == 101
        assert response.json()["current"] == 0


def test_two_device_portfolio_settings_and_forbidden_routes(hosted_app):
    with TestClient(hosted_app["app"], base_url=ORIGIN) as client:
        dev_a = _headers(COOKIE_A, CSRF_A)
        dev_b = _headers(COOKIE_B, CSRF_B)

        # Device A creates a party record; Device B reads it and portfolio summary.
        created = client.post(
            "/api/parties",
            json={
                "idempotencyKey": str(uuid4()),
                "expectedRevision": 0,
                "confirmedNewParty": True,
                "partyKind": "individual",
                "displayName": "Oak Owner",
                "contacts": [{"methodKind": "email", "value": "oak@example.invalid"}],
            },
            headers=dev_a,
        )
        assert created.status_code == HTTP_CREATED, created.text
        party_id = created.json()["id"]

        fetched = client.get(f"/api/parties/{party_id}", headers=dev_b)
        assert fetched.status_code == HTTP_OK
        assert fetched.json()["displayName"] == "Oak Owner"
        assert client.get("/api/portfolio/status-summary", headers=dev_b).status_code == HTTP_OK

        # Operator Settings shows unlimited Pilot, settled usage, and honest unavailable H05 protection.
        settings = client.get(SETTINGS_ROUTE, headers=dev_b)
        assert settings.status_code == HTTP_OK
        body = settings.json()
        assert body["subscription"]["measurement_state"] == "known"
        assert body["subscription"]["active_units"] == 0
        assert body["subscription"]["measured_at"] is not None
        assert body["subscription"]["available_units"] is None
        assert body["subscription"]["overage"] == 0
        assert body["usage"]["state"] == "ready"
        assert body["usage"]["data"]["usable_bytes"] == UNMETERED_USABLE_BYTES
        assert body["usage"]["data"]["used_bytes"] > 0
        assert body["usageBreakdown"]["reservedBytes"] == 0
        assert body["protection"]["state"] == "unavailable"

        # Two-device unfinished-form draft lease: Device A holds lease, Device B conflicts (409).
        draft_id = str(uuid4())
        lease_a = client.post(
            f"/api/hosted/drafts/{draft_id}/lease",
            json={"token": "L" * 43, "expectedRevision": 0},
            headers=dev_a,
        )
        assert lease_a.status_code == HTTP_OK
        lease_b = client.post(
            f"/api/hosted/drafts/{draft_id}/lease",
            json={"token": "M" * 43, "expectedRevision": 0},
            headers=dev_b,
        )
        assert lease_b.status_code == HTTP_CONFLICT

        # Forbidden local-only prefixes stay blocked (403).
        assert client.get("/api/workspace/status", headers=dev_a).status_code == HTTP_FORBIDDEN


def test_507_physical_and_logical_exhaustion_preserves_state_and_closed_readiness(hosted_app):
    with TestClient(hosted_app["app"], base_url=ORIGIN) as client:
        dev_a = _headers(COOKIE_A, CSRF_A)
        payload = {
            "idempotencyKey": "prop-quota-1",
            "expectedRevision": 0,
            "displayName": "Blocked Property",
            "propertyType": "single_family",
            "addressLine1": "200 Pine St",
            "city": "Portland",
            "stateProvince": "OR",
            "postalCode": "97201",
            "countryCode": "US",
            "timeZone": "America/Los_Angeles",
        }

        # Physical inode exhaustion fails with 507 and zero DB writes.
        hosted_app["state"]["headroom"] = PhysicalQuotaHeadroom(
            workspace_available_bytes=64 * MIB,
            workspace_available_inodes=10,
            control_available_bytes=8 * MIB,
            control_available_inodes=512,
            scratch_available_bytes=32 * MIB,
            scratch_available_inodes=512,
        )
        inode_resp = client.post("/api/properties", json=payload, headers=dev_a)
        assert inode_resp.status_code == HTTP_INSUFFICIENT_STORAGE
        assert inode_resp.json()["detail"]["code"] == "hosted_storage_quota_exceeded"

        # Physical byte exhaustion fails with 507.
        hosted_app["state"]["headroom"] = PhysicalQuotaHeadroom(
            workspace_available_bytes=1024,
            workspace_available_inodes=2048,
            control_available_bytes=8 * MIB,
            control_available_inodes=512,
            scratch_available_bytes=32 * MIB,
            scratch_available_inodes=512,
        )
        byte_resp = client.post("/api/properties", json=payload, headers=dev_a)
        assert byte_resp.status_code == HTTP_INSUFFICIENT_STORAGE

        # Zero properties committed after physical 507 rejections.
        with hosted_app["business_engine"].connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM properties")).scalar_one() == 0

        # Restore healthy physical headroom; under unmetered_fair_use high logical usage still admits writes.
        hosted_app["state"]["headroom"] = _healthy_headroom()
        with immediate_transaction(hosted_app["access_engine"]) as conn:
            conn.execute(
                text("UPDATE main.usage_state SET committed_db_bytes = :used WHERE id = 1"),
                {"used": 50_000_000},
            )
        unmetered_resp = client.post(
            "/api/parties",
            json={
                "idempotencyKey": str(uuid4()),
                "expectedRevision": 0,
                "confirmedNewParty": True,
                "partyKind": "individual",
                "displayName": "Unmetered Owner",
                "contacts": [{"methodKind": "email", "value": "unmetered@example.invalid"}],
            },
            headers=dev_a,
        )
        assert unmetered_resp.status_code == HTTP_CREATED, unmetered_resp.text

        # When readiness is False (missing H05 protection), business routes return 503.
        hosted_app["state"]["ready"] = False
        assert client.get("/api/properties", headers=dev_a).status_code == HTTP_SERVICE_UNAVAILABLE
        # Settings endpoint remains available to authenticated session.
        assert client.get(SETTINGS_ROUTE, headers=dev_a).status_code == HTTP_OK


def test_free_storage_admission_releases_on_error_and_marks_unknown_on_crash(hosted_app):
    admission: FreeStorageAdmission = hosted_app["admission"]
    usage: UsageAccountingStore = hosted_app["usage"]

    with pytest.raises(HostedAccessError):
        with admission.reserve_request(CRASH_RESERVE_BYTES, write=True, source_epoch=1):
            raise HostedAccessError("bad_request", "Rejected", 400)
    assert usage.read_usage().reserved_bytes == 0

    with pytest.raises(RuntimeError):
        with admission.reserve_request(CRASH_RESERVE_BYTES, write=True, source_epoch=1):
            raise RuntimeError("simulated crash")
    assert usage.read_usage().reserved_bytes == CRASH_RESERVE_BYTES

    reconciled, count = usage.reconcile_unknown()
    assert count == 1
    assert reconciled.reserved_bytes == 0
    assert not admission.usage_changed.is_set()
    for _ in range(2):
        with admission.reserve_request(CRASH_RESERVE_BYTES, write=True, source_epoch=1) as outcome:
            outcome.status_code = 200
    assert admission.usage_changed.is_set()


def test_hosted_business_roots_cover_all_non_forbidden_business_api_routes(hosted_app):
    missing = sorted(
        {
            path.split("/")[2]
            for path in create_app().openapi()["paths"]
            if path.startswith("/api/")
            and not path.startswith("/api/hosted/")
            and not any(
                path == prefix or path.startswith(prefix + "/") for prefix in FORBIDDEN_PREFIXES
            )
            and path.split("/")[2] not in BUSINESS_ROOTS
        }
    )
    assert missing == [], f"Business API roots missing from BUSINESS_ROOTS: {missing}"

    with TestClient(hosted_app["app"], base_url=ORIGIN) as client:
        response = client.get("/api/inspection-work?limit=3", headers=_headers(COOKIE_A, CSRF_A))
        assert response.status_code == HTTP_OK, response.text


def test_protected_workspace_allows_feedback_and_invite_urls_and_rejects_unknown_keys(
    tmp_path: Path,
):
    workspace = tmp_path / "workspace"
    control = tmp_path / "control"
    workspace.mkdir(mode=0o700)
    control.mkdir(mode=0o700)
    ws_config = tmp_path / "workspace.json"
    cfg = SimpleNamespace(
        workspace_configuration=ws_config,
        access_database=control / "access.sqlite",
    )

    ws_config.write_text(
        json.dumps(
            {
                "localWorkspacePath": str(workspace),
                "feedbackFormUrl": "https://docs.google.com/forms/d/e/test-feedback/viewform",
                "inviteRequestUrl": "https://docs.google.com/forms/d/e/test-invite/viewform",
            }
        ),
        encoding="utf-8",
    )
    ws_config.chmod(0o600)
    assert protected_workspace(cfg) == workspace.resolve()

    active_ws = workspace / "active"
    active_ws.mkdir(mode=0o700)
    runtime_cfg_path = write_runtime_workspace_config(ws_config, active_ws, control)
    runtime_payload = json.loads(runtime_cfg_path.read_text(encoding="utf-8"))
    assert runtime_payload == {
        "localWorkspacePath": str(active_ws),
        "feedbackFormUrl": "https://docs.google.com/forms/d/e/test-feedback/viewform",
        "inviteRequestUrl": "https://docs.google.com/forms/d/e/test-invite/viewform",
    }

    ws_config.write_text(
        json.dumps({"localWorkspacePath": str(workspace), "backupDestinationPath": "/tmp/nope"}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="owned workspace mount"):
        protected_workspace(cfg)


def test_operator_entry_physical_headroom_measures_active_workspace_not_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_read_physical_headroom must inspect active_workspace (e.g. /business/workspace), not /business."""
    import inspect
    import os

    from app.modules.hosted_access.infrastructure import operator_entry

    parent_dir = tmp_path / "business"
    active_ws = parent_dir / "workspace"
    control_dir = tmp_path / "control"
    scratch_dir = tmp_path / "scratch"
    for directory in (parent_dir, active_ws, control_dir, scratch_dir):
        directory.mkdir(parents=True, exist_ok=True)

    seen_paths: list[Path] = []
    real_statvfs = os.statvfs

    def _fake_statvfs(path):
        seen_paths.append(Path(path))
        return real_statvfs(path)

    monkeypatch.setattr(operator_entry.os, "statvfs", _fake_statvfs)
    headroom = operator_entry._read_physical_headroom(active_ws, control_dir, scratch_dir)
    assert seen_paths == [active_ws, control_dir, scratch_dir]
    assert headroom.workspace_available_bytes >= 0

    source = inspect.getsource(operator_entry.candidate)
    assert "_read_physical_headroom(\n" in source or "_read_physical_headroom(" in source
    assert (
        "_read_physical_headroom(\n                                active_workspace," in source
        or "_read_physical_headroom(active_workspace," in source
    )


def test_validate_active_workspace_identity_enforces_binding_match(tmp_path: Path) -> None:
    from uuid import UUID

    from app.modules.hosted_access.infrastructure.operator_entry import (
        validate_active_workspace_identity,
    )

    ws_root = tmp_path / "active"
    assigned = UUID("b3f03046-5f20-441b-9290-b3ada6eddeee")
    other = "e31c7735-be05-40c3-9fe2-8262ec0eb5e2"

    # Uninitialized directory passes cleanly
    ws_root.mkdir()
    validate_active_workspace_identity(ws_root, str(assigned))

    # Initialized workspace with matching ID passes
    service = WorkspaceService(
        LocalConfig(workspace_path=ws_root, config_path=tmp_path / "config.json")
    )
    service.initialize(assigned_id=assigned)
    validate_active_workspace_identity(ws_root, str(assigned))

    # Mismatched workspace.json fails fast
    with pytest.raises(ValueError, match="manifest does not match"):
        validate_active_workspace_identity(ws_root, other)

    # Matching workspace.json but mismatched workspace_metadata.workspace_id fails fast
    manifest = json.loads(service.paths.manifest.read_text(encoding="utf-8"))
    manifest["workspaceId"] = other
    service.paths.manifest.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="database does not match"):
        validate_active_workspace_identity(ws_root, other)


def test_ensure_initial_usage_state_bootstraps_once_for_initialized_workspace(
    tmp_path: Path,
) -> None:
    from uuid import UUID

    from app.modules.hosted_access.infrastructure.operator_entry import ensure_initial_usage_state
    from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
    from app.platform.config import application_root

    ws_root = tmp_path / "active"
    ws_root.mkdir()
    access_db = tmp_path / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=application_root())
    access_engine = create_sqlite_engine(access_db)
    assigned = UUID("b3f03046-5f20-441b-9290-b3ada6eddeee")
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO access_meta "
                "(id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
                "claim_assignment_revision, issuer, subject, email_key, effective_access, "
                "access_epoch, session_generation, not_before, effective_policy_id, "
                "plan_code, policy_version, max_units, max_members, storage_mode, usable_bytes, "
                "subscription_lifecycle, subscription_effective_at, subscription_expires_at, "
                "policy_revision, maintenance_operation_id, restore_generation, revision) "
                "VALUES (1, :d, :o, :w, :b, 1, NULL, :i, NULL, :e, 'disabled', 1, 1, 0, :p, "
                "'pilot', 1, NULL, 1, 'unmetered_fair_use', NULL, 'active', 0, NULL, 1, NULL, 1, 1)"
            ),
            {
                "d": str(uuid4()),
                "o": OPERATOR_ID,
                "w": str(assigned),
                "b": str(uuid4()),
                "i": ISSUER,
                "e": f"{ISSUER}:demo@example.invalid",
                "p": str(uuid4()),
            },
        )

    # Uninitialized workspace directory is a no-op
    biz_db = ws_root / "database" / "property-management.sqlite"
    biz_engine = create_sqlite_engine(biz_db)
    store = UsageAccountingStore(access_engine, biz_engine, clock=lambda: NOW)
    ensure_initial_usage_state(store, ws_root)
    assert store.read_usage() is None
    biz_engine.dispose()

    # Initialized workspace bootstraps usage_state once and is idempotent on repeat calls
    WorkspaceService(
        LocalConfig(workspace_path=ws_root, config_path=tmp_path / "config.json")
    ).initialize(assigned_id=assigned)
    biz_engine = create_sqlite_engine(biz_db)
    store = UsageAccountingStore(access_engine, biz_engine, clock=lambda: NOW)
    ensure_initial_usage_state(store, ws_root)
    first = store.read_usage()
    assert first is not None
    assert first.committed_db_bytes > 0
    assert first.revision == 1

    ensure_initial_usage_state(store, ws_root)
    second = store.read_usage()
    assert second == first
    biz_engine.dispose()
    access_engine.dispose()


def _set_capacity(env, limit):
    with immediate_transaction(env["access_engine"]) as db:
        db.execute(
            text(
                "UPDATE access_meta SET plan_code='custom', max_units=:limit, policy_revision=policy_revision+1"
            ),
            {"limit": limit},
        )


def _office():
    return {
        "expectedPropertyRevision": 0,
        "idempotencyKey": str(uuid4()),
        "displayName": "Oak offices",
        "addressLine1": "10 Oak Road",
        "city": "Portland",
        "countryCode": "US",
        "region": "OR",
        "propertyType": "office",
        "inventoryLayout": "office_suites",
        "ownerships": [{"ownerKind": "local_operator"}],
        "spaces": [{"displayName": "Suite A"}, {"displayName": "Suite B"}],
    }


def _inventory_counts(env):
    with env["business_engine"].connect() as db:
        return db.exec_driver_sql(
            "SELECT (SELECT count(*) FROM properties), (SELECT count(*) FROM spaces), "
            "(SELECT count(*) FROM audit_events), (SELECT count(*) FROM portfolio_inventory_operations)"
        ).one()


def test_capacity_inventory_atomicity_and_replay(hosted_app, monkeypatch):
    app = hosted_app["app"]
    payload = _office()
    with TestClient(app, base_url=ORIGIN, headers=_headers(COOKIE_A, CSRF_A)) as client:
        _set_capacity(hosted_app, 1)
        before = _inventory_counts(hosted_app)
        rejected = client.post("/api/properties", json=payload)
        assert rejected.status_code == 409, rejected.text
        detail = rejected.json()["detail"]
        assert detail["code"] == "unit_limit_exceeded"
        assert (detail["current"], detail["required"], detail["available"]) == (0, 2, 1)
        assert _inventory_counts(hosted_app) == before
        _set_capacity(hosted_app, 2)
        created = client.post("/api/properties", json=payload)
        assert created.status_code == 201, created.text
        _set_capacity(hosted_app, 1)
        retained = _inventory_counts(hosted_app)
        with monkeypatch.context() as blocked:
            blocked.setattr(app.state, "workspace_guard", None)
            assert client.post("/api/properties", json=payload).json() == created.json()
        assert _inventory_counts(hosted_app) == retained
        path = "/api/properties/" + created.json()["id"]
        archived = client.post(
            path + "/archive",
            json={"expectedPropertyRevision": 1, "confirmed": True, "idempotencyKey": str(uuid4())},
        )
        assert archived.status_code == 200, archived.text
        restore = {"expectedPropertyRevision": 2, "idempotencyKey": str(uuid4())}
        assert client.post(path + "/restore", json=restore).status_code == 409
        assert app.state.active_unit_count() == 0
        _set_capacity(hosted_app, 2)
        assert client.post(path + "/restore", json=restore).status_code == 200
        assert app.state.active_unit_count() == 2


def test_capacity_suite_writes_and_unrelated_edit(hosted_app, monkeypatch):
    from app.modules.portfolio.infrastructure.unit_of_work import _SQLitePortfolioTransaction
    from unittest.mock import Mock

    app = hosted_app["app"]
    with TestClient(app, base_url=ORIGIN, headers=_headers(COOKIE_A, CSRF_A)) as client:
        _set_capacity(hosted_app, 2)
        created = client.post("/api/properties", json=_office()).json()
        space = "/api/spaces/" + created["spaces"][0]["id"]
        suites = "/api/properties/" + created["id"] + "/spaces"

        def command(revision, **fields):
            return {"expectedPropertyRevision": revision, "idempotencyKey": str(uuid4()), **fields}

        assert client.post(suites, json=command(1, displayName="Third")).status_code == 409
        assert client.post(space + "/archive", json=command(1, confirmed=True)).status_code == 200
        assert client.post(suites, json=command(2, displayName="Third")).status_code == 201
        assert client.post(space + "/restore", json=command(3)).status_code == 409
        count = Mock(side_effect=AssertionError("unexpected capacity query"))
        monkeypatch.setattr(_SQLitePortfolioTransaction, "active_unit_count", count)
        other = "/api/spaces/" + created["spaces"][1]["id"]
        assert client.patch(other, json=command(3, displayName="Renamed")).status_code == 200
        count.assert_not_called()


def test_capacity_missing_terms_and_guard_fail_closed(hosted_app, monkeypatch):
    from app.modules.hosted_access.application.standalone_policy import (
        HostedEntitlementUnavailableError,
    )
    from app.platform.workspace_guard import FileWorkspaceGuard, WorkspaceGuardContentionError

    app = hosted_app["app"]
    guard = FileWorkspaceGuard(app.state.workspace_guard.lock_path)

    def unavailable():
        with pytest.raises(WorkspaceGuardContentionError), guard.acquire(blocking=False):
            pytest.fail("live terms read without workspace guard")
        raise HostedEntitlementUnavailableError("private")

    with TestClient(app, base_url=ORIGIN, headers=_headers(COOKIE_A, CSRF_A)) as client:
        payload = _office()
        before = _inventory_counts(hosted_app)
        monkeypatch.setattr(app.state.entitlement_policy, "read", unavailable)
        usage = hosted_app["usage"]
        for _ in range(3):
            denied = client.post("/api/properties", json=payload)
            assert denied.status_code == 503
            assert denied.json()["detail"]["code"] == "hosted_entitlement_unavailable"
            assert denied.json()["detail"]["outcome"] == "rejected"
            assert "private" not in denied.text
            assert usage.read_usage().reserved_bytes == 0
        with guard.acquire(blocking=False):
            monkeypatch.setattr(app.state, "workspace_guard", None)
            failed = client.post("/api/properties", json=payload)
            assert failed.status_code == 503
            assert "outcome" not in failed.json()["detail"]
            assert usage.read_usage().reserved_bytes > 0
            assert usage.reconcile_unknown()[1] == 1
        assert _inventory_counts(hosted_app) == before


def test_inventory_middleware_errors(hosted_app):
    state = hosted_app["state"]
    with TestClient(
        hosted_app["app"], base_url=ORIGIN, headers=_headers(COOKIE_A, CSRF_A)
    ) as client:

        def check(status, code, **headers):
            response = client.post("/api/properties", json=_office(), headers=headers)
            assert response.status_code == status, response.text
            detail = response.json()["detail"]
            assert detail["code"] == code
            assert set(detail) == {"code", "message"}

        check(403, "hosted_csrf_rejected", Origin=CENTRAL_ORIGIN)
        state["maintenance"] = True
        check(503, "maintenance_in_progress")
        state["maintenance"] = False
        state["ready"] = False
        check(503, "hosted_session_unavailable")
        state["ready"] = True
        check(409, "hosted_draft_lease_conflict", **{"X-EPM-Prepared-Form": str(uuid4())})
        assert hosted_app["app"].state.active_unit_count() == 0


def _single_office(name):
    return _office() | {
        "displayName": name,
        "addressLine1": name + " Road",
        "spaces": [{"displayName": "Suite A"}],
    }


class _ContendingGuard:
    """Force both writers to reach the real OS lock, in a known order."""

    def __init__(self, guard, channel, first):
        self.guard = guard
        self.channel = channel
        self.first = first

    def wait_for(self, message):
        assert self.channel.poll(30) and self.channel.recv() == message

    @contextmanager
    def acquire(self, **options):
        from app.platform.workspace_guard import WorkspaceGuardContentionError

        if self.first:
            with self.guard.acquire(**options):
                self.channel.send("locked")
                self.wait_for("contended")
                yield
        else:
            self.wait_for("locked")
            with pytest.raises(WorkspaceGuardContentionError), self.guard.acquire(blocking=False):
                pytest.fail("independent writer bypassed the workspace lock")
            self.channel.send("contended")
            with self.guard.acquire(**options):
                yield


def _deliver_limit(binding, engine, guard, count):
    from app.modules.hosted_access.application.managed_provider import ProviderDenied
    from app.modules.hosted_access.application.source_contracts import ApplyPolicy, SourceCommand
    from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
    from app.platform.hosted_contracts.authority import ServiceAuthority
    from app.platform.hosted_contracts.operations import CommandIntent, OperationState
    from app.platform.hosted_contracts.semantic import semantic_hash

    actor = ServiceAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=binding.scope,
        service="admin",
        authenticated_channel_ref="relay:admin-1",
    )
    intent = CommandIntent[ApplyPolicy](
        deployment_id=DEPLOYMENT_ID,
        scope=binding.scope,
        kind="apply_policy",
        expected_revision=2,
        access_epoch=1,
        payload=ApplyPolicy(
            binding_id=BINDING_ID,
            resource_generation=1,
            policy_id=str(uuid4()),
            plan_code="custom",
            policy_version=1,
            max_units=1,
            storage_mode="unmetered_fair_use",
            subscription_lifecycle="active",
            subscription_effective_at=NOW,
            subscription_expires_at=None,
            policy_revision=3,
            admission_hash="a" * 64,
        ),
    )
    command = SourceCommand(
        operation_id=str(uuid4()),
        idempotency_key="downgrade",
        intent=intent,
        request_hash=semantic_hash(intent),
    )
    service = SourceLifecycle(
        engine,
        mutation=lambda: immediate_transaction(engine),
        binding=lambda: binding,
        clock=lambda: NOW,
        workspace_guard=guard,
        active_unit_count=count,
    )
    try:
        result = service.execute(actor, command)
    except ProviderDenied:
        return "denied"
    assert result.state == OperationState.SUCCEEDED
    assert service.execute(actor, command) == result
    return "applied"


def _competing_create(path, access, guard):
    from fastapi import HTTPException
    from app.bootstrap.subscription import inventory_admission
    from app.modules.audit.application.recorder import AuditRecorder
    from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
    from app.modules.hosted_access.infrastructure.entitlement_policy import LiveHostedPolicy
    from app.modules.portfolio.api.router import _create, PropertyCreateRequest
    from app.modules.portfolio.application.service import PortfolioService
    from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
    from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
    from app.modules.portfolio.infrastructure.unit_of_work import SQLitePortfolioUnitOfWork

    state = SimpleNamespace(workspace_guard=guard, entitlement_policy=LiveHostedPolicy(access))
    store = SQLitePortfolioUnitOfWork(
        path,
        AuditRecorder(SQLiteAuditRepository(path)),
        party_operations=SQLitePartyOperations(path),
        inventory_admission=lambda: inventory_admission(SimpleNamespace(state=state)),
    )
    service = PortfolioService(store, time_zone_resolver=BundledAddressTimeZoneResolver())
    request = PropertyCreateRequest.model_validate(_single_office("Second"))
    try:
        service.create_property(
            _create(request), expected_revision=0, idempotency_key=request.idempotencyKey
        )
        return 201
    except HTTPException as exc:
        assert exc.detail["code"] == "unit_limit_exceeded"
        return exc.status_code
    finally:
        store.engine.dispose()


def _capacity_worker(paths, channel, action, first):
    from app.modules.hosted_access.infrastructure.entitlement_policy import workspace_policy_guard
    from app.modules.portfolio.infrastructure.directory_reader import active_unit_count

    access_path, business_path, binding = paths
    access = create_sqlite_engine(access_path)
    business = create_sqlite_engine(business_path)

    def count():
        with business.connect() as db:
            return active_unit_count(db)

    try:
        guard = _ContendingGuard(workspace_policy_guard(access_path), channel, first)
        if action == "downgrade":
            result = _deliver_limit(binding, access, guard, count)
        else:
            result = _competing_create(business_path, access, guard)
        channel.send(result)
    finally:
        business.dispose()
        access.dispose()
        channel.close()


@pytest.mark.parametrize(
    ("action", "child_first", "expected"),
    [
        ("create", False, (201, 409, 2)),
        ("downgrade", False, (201, "denied", 2)),
        ("downgrade", True, (409, "applied", 1)),
    ],
)
def test_capacity_process_race(hosted_app, action, child_first, expected):
    from multiprocessing import get_context

    env = hosted_app
    app = env["app"]
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    paths = (
        Path(env["access_engine"].url.database),
        Path(env["business_engine"].url.database),
        env["binding"],
    )
    with TestClient(app, base_url=ORIGIN, headers=_headers(COOKIE_A, CSRF_A)) as client:
        original = _single_office("Original")
        receipt = client.post("/api/properties", json=original)
        assert receipt.status_code == 201, receipt.text
        _set_capacity(env, 2)
        baseline = _inventory_counts(env)
        process = ctx.Process(target=_capacity_worker, args=(paths, child, action, child_first))
        process.start()
        child.close()
        guard = app.state.workspace_guard
        try:
            app.state.workspace_guard = _ContendingGuard(guard, parent, not child_first)
            response = client.post("/api/properties", json=_single_office("First"))
            assert parent.poll(30)
            other = parent.recv()
            process.join(30)
            assert process.exitcode == 0
        finally:
            app.state.workspace_guard = guard
            parent.close()
            if process.is_alive():
                process.terminate()
                process.join(5)
        limit = app.state.entitlement_policy.read().max_units
        assert (response.status_code, other, limit) == expected
        assert app.state.active_unit_count() == limit
        if action == "downgrade" and child_first:
            detail = response.json()["detail"]
            assert detail["code"] == "unit_limit_exceeded"
            assert detail["outcome"] == "rejected"
            assert detail["policy_revision"] == 3
            assert (detail["current"], detail["limit"], detail["available"]) == (1, 1, 0)
            assert _inventory_counts(env) == baseline
        assert tuple(_inventory_counts(env))[:2] == (limit, limit)
        before = _inventory_counts(env)
        assert client.post("/api/properties", json=original).json() == receipt.json()
        assert _inventory_counts(env) == before


@pytest.fixture(scope="module")
def reviewed_catalog(tmp_path_factory):
    from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
        bootstrap_workspace_policies,
    )

    path = tmp_path_factory.mktemp("catalog") / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, path, application_directory=APPLICATION)
    engine = create_sqlite_engine(path)
    try:
        with immediate_transaction(engine) as db:
            db.execute(
                text("""INSERT INTO control_meta
            (id,deployment_id,public_base_domain,login_origin,registry_generation,created_at)
            VALUES (1,:dep,'epmdemo.xyz',:login,1,:now)"""),
                dict(dep=DEPLOYMENT_ID, login=CENTRAL_ORIGIN, now=NOW),
            )
            catalog = bootstrap_workspace_policies(
                db, created_at=NOW, application_directory=APPLICATION
            )
            assert all(
                policy.is_test_only == 1
                for policy, _ in catalog.values()
                if policy.plan_code != "pilot"
            )
            return {policy.plan_code: policy for policy, _ in catalog.values()}
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("plan", "units"),
    [
        ("starter", 10),
        ("growth", 25),
        ("professional", 50),
        ("business", 100),
        ("trial", 100),
        ("pilot", 101),
    ],
)
def test_capacity_real_plan_edges(hosted_app, reviewed_catalog, plan, units):
    env = hosted_app
    if plan != "pilot":
        policy = reviewed_catalog[plan]
        assert policy.max_units == units
        with immediate_transaction(env["access_engine"]) as db:
            db.execute(
                text("""UPDATE access_meta SET effective_policy_id=:policy_id, policy_version=:version, plan_code=:plan, max_units=:units,
               subscription_lifecycle=:lifecycle,policy_revision=2"""),
                dict(
                    policy_id=policy.policy_id,
                    version=policy.policy_version,
                    plan=policy.plan_code,
                    units=policy.max_units,
                    lifecycle="trial" if plan == "trial" else "active",
                ),
            )
    app = env["app"]
    with TestClient(app, base_url=ORIGIN, headers=_headers(COOKIE_A, CSRF_A)) as client:
        payload = _office() | {"spaces": [{"displayName": f"Suite {i}"} for i in range(units)]}
        created = client.post("/api/properties", json=payload)
        assert created.status_code == 201, created.text
        assert app.state.active_unit_count() == units
        before = _inventory_counts(env)
        extra = client.post("/api/properties", json=_single_office("Extra"))
        if plan == "pilot":
            assert extra.status_code == 201, extra.text
            assert app.state.active_unit_count() == units + 1
        else:
            assert extra.status_code == 409, extra.text
            assert extra.json()["detail"]["code"] == "unit_limit_exceeded"
            assert _inventory_counts(env) == before
