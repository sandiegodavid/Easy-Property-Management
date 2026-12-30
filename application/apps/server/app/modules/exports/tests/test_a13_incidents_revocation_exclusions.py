"""Slice A13 tests: Admin incident controls, alerts, revocation, periodic sweep & backup exclusions."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import time
from uuid import uuid4
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from app.modules.exports.api.router import EXPORTS_ROUTE_PREFIX
from app.modules.exports.application.authorization import ExportAuthPrincipal
from app.modules.exports.application.delivery import (
    ExportStreamAbortedError,
    StreamOpenContext,
)
from app.modules.exports.application.incident_controls import (
    AdminIncidentActionRequest,
    validate_incident_reason,
    validate_support_reference,
)
from app.modules.exports.application.service import AdmitExportInput, ExportRequestCredentials
from app.modules.exports.application.store_ports import SecurityAuditEventRequest
from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    ExportActorKind,
    ExportEventType,
    ExportJobState,
    ExportStoreError,
)
from app.modules.exports.domain.models import DisclosureOptions
from app.modules.exports.tests.test_a11_api_and_contracts import (
    CENTRAL_ORIGIN,
    COOKIE_NAME,
    _build_hosted_test_app,
    _init_standalone_workspace,
)
from app.modules.exports.tests.test_a3_authorization import _HostedFixture, _h
from app.modules.hosted_access.application.identity_setup import DAY
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.host_agent.infrastructure.identity_relay import (
    IdentityRelay,
)
from app.modules.hosted_access.application.handoff_channel import (
    ExecuteExportsIncidentAction,
    InspectExports,
)
from app.modules.hosted_access.application.source_contracts import (
    Disable,
    Drain,
    Enable,
    MaintenanceFence,
    Revoke,
    SourceCommand,
    VerifyRestoreBinding,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import LifecycleProof
from app.modules.hosted_access.infrastructure.team_service import (
    AcceptTransferInput,
    InitiateTransferInput,
    _transfer_complete_hash,
    _transfer_initiate_hash,
)
from app.modules.hosted_admin.api.router import build_admin_lite_router
from app.modules.hosted_admin.infrastructure.admin_control import AdminControlService
from app.modules.hosted_admin.infrastructure.policy_bootstrap import bootstrap_pilot_v1_policy
from app.modules.hosted_admin.infrastructure.schema_store import DeploymentMetadata, bind_deployment
from app.modules.workspace.application.backup_service import BackupService
from app.modules.workspace.infrastructure.encrypted_archive import decrypt_archive_to_zip
from app.modules.workspace.infrastructure.portable_export import (
    _FORBIDDEN_ARCHIVE_FILENAMES,
    _FORBIDDEN_EXPORT_TABLES,
)
from app.platform.config import application_root
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine


def _seed_live_session(
    fixture: _HostedFixture, member_id: str, subject: str
) -> tuple[str, str, str]:
    import secrets

    token = secrets.token_urlsafe(32)
    session_id = str(uuid4())
    csrf = DestinationIdentity.csrf_token(token)
    with fixture.access_engine.begin() as conn:
        meta = (
            conn.execute(
                text("SELECT session_generation, access_epoch FROM main.access_meta WHERE id=1")
            )
            .mappings()
            .one()
        )
        m_gen = int(
            conn.execute(
                text("SELECT session_generation FROM main.workspace_members WHERE member_id=:mid"),
                {"mid": member_id},
            ).scalar_one()
        )
        conn.execute(
            text(
                "INSERT INTO main.access_sessions ("
                "session_hash, csrf_hash, member_id, member_session_generation, "
                "actor_subject, handoff_id, generation, access_epoch, issued_at, "
                "expires_at, managed_valid_until, last_seen_at, revoked_at, "
                "session_id, managed_session_id, managed_observation_revision, "
                "revocation_valid_until, remembered_until, remembered, display_label, "
                "renewed_from_session_id"
                ") VALUES ("
                ":sh, :ch, :mid, :mgen, :sub, :hid, :gen, :epoch, :now, "
                ":exp, :exp, :now, NULL, :sid, :msid, 1, :rev_until, :rem, 0, 'Browser', NULL)"
            ),
            {
                "sh": _h(token),
                "ch": _h(csrf),
                "mid": member_id,
                "mgen": m_gen,
                "sub": subject,
                "hid": str(uuid4()),
                "gen": int(meta["session_generation"]),
                "epoch": int(meta["access_epoch"]),
                "now": fixture.now[0],
                "exp": fixture.now[0] + DAY,
                "sid": session_id,
                "msid": str(uuid4()),
                "rev_until": fixture.now[0] + DAY,
                "rem": fixture.now[0] + 7 * DAY,
            },
        )
    return session_id, token, csrf


def _wait_terminal(client: TestClient, op_id: str, headers: dict[str, str]) -> dict:
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        res = client.get(f"{EXPORTS_ROUTE_PREFIX}/{op_id}", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        if body["lifecycleState"] in {
            "complete",
            "partial",
            "failed",
            "canceled",
            "interrupted",
        }:
            return body
        time.sleep(0.05)
    raise AssertionError("Export did not reach a terminal state in time")


def _admit_hosted_export(
    client: TestClient,
    fixture: _HostedFixture,
    primary_sid: str,
    headers: dict[str, str],
    *,
    request_key: str,
    subject: str = "sub-primary",
) -> dict:
    prev = client.post(
        f"{EXPORTS_ROUTE_PREFIX}/preview",
        headers=headers,
        json={"formatVersion": "1.0", "datasets": ["portfolio/properties"]},
    )
    assert prev.status_code == 200, prev.text
    digest = prev.json()["selectionDigest"]

    ch = client.post(
        f"{EXPORTS_ROUTE_PREFIX}/challenges/generate",
        headers=headers,
        json={
            "requestKey": request_key,
            "formatVersion": "1.0",
            "datasets": ["portfolio/properties"],
        },
    )
    assert ch.status_code == 200, ch.text
    ch_body = ch.json()
    signed_grant = fixture.sign_recent_grant(
        challenge_id=ch_body["challengeId"],
        session_id=primary_sid,
        request_hash=ch_body["requestHash"],
        subject=subject,
    )

    admit = client.post(
        EXPORTS_ROUTE_PREFIX,
        headers=headers,
        json={
            "requestKey": request_key,
            "formatVersion": "1.0",
            "datasets": ["portfolio/properties"],
            "expectedSelectionDigest": digest,
            "recentAuthGrant": signed_grant.get_secret_value(),
        },
    )
    assert admit.status_code == 202, admit.text
    return admit.json()


def test_validate_incident_reason_rules() -> None:
    """A13-02 & A13-04: reason_code matches SQLite CODE DDL and support_reference forbids wildcards."""
    assert validate_incident_reason("inc_2026_spool_1") == "inc_2026_spool_1"
    for bad in (
        "",
        "ab",
        "1starts_with_digit",
        "inc_2026_spool:1",
        "inc-2026-dash",
        "Has Uppercase",
        "contains space",
        "bad;drop",
        None,
    ):
        with pytest.raises(ExportStoreError) as exc:
            validate_incident_reason(bad)
        assert exc.value.code == "reason_required"

    assert validate_support_reference(None) is None
    assert validate_support_reference("A1B2C3D4-E5F6") == "A1B2C3D4-E5F6"
    for bad_ref in ("%", "abc%", "abc_123", "a;drop", "z" * 37):
        with pytest.raises(ExportStoreError) as exc:
            validate_support_reference(bad_ref)
        assert exc.value.code == "invalid_support_reference"


def test_admin_incident_controls_sanitized_alerts_and_actions(tmp_path: Path) -> None:
    """Verify sanitized inspection, support-ref lookup, alerts, suspend/resume, invalidate & retry."""
    app, fixture, listener, sock_dir, _serve = _build_hosted_test_app(tmp_path, recovery_mode=False)
    origin = fixture.binding.target_origin
    primary_sid, primary_tok, primary_csrf = fixture.seed_session(
        fixture.primary_member_id, "sub-primary"
    )
    headers = {
        "Origin": origin,
        "Cookie": f"{COOKIE_NAME}={primary_tok}",
        "X-EPM-CSRF": primary_csrf,
    }
    try:
        with TestClient(app, base_url=origin) as client:
            admitted = _admit_hosted_export(
                client, fixture, primary_sid, headers, request_key="a13-admin-inc-0001"
            )
            op_id = admitted["operationId"]
            done = _wait_terminal(client, op_id, headers)
            assert done["lifecycleState"] == "complete"
            assert done["artifactState"] == "available"

            rt = app.state.hosted_exports_runtime
            svc = rt.get_service()
            support_ref = op_id[:12].upper()

            # Seed denial & failure spike events within 15m window.
            ws_id = fixture.ws_id
            for i in range(5):
                svc._store.record_security_event(  # noqa: SLF001
                    SecurityAuditEventRequest(
                        workspace_id=ws_id,
                        workspace_generation=fixture.binding.resource_generation,
                        operation_id=None,
                        event_type=ExportEventType.ACCESS_DENIED,
                        actor_kind=ExportActorKind.MEMBER,
                        actor_id="non-primary",
                        correlation_id=f"deny-{i}",
                        reason_code="capability_missing",
                    ),
                    now_ms=fixture.now[0],
                )
            for i in range(3):
                svc._store.record_security_event(  # noqa: SLF001
                    SecurityAuditEventRequest(
                        workspace_id=ws_id,
                        workspace_generation=fixture.binding.resource_generation,
                        operation_id=op_id,
                        event_type=ExportEventType.OPERATION_FAILED,
                        actor_kind=ExportActorKind.SYSTEM,
                        actor_id="worker",
                        correlation_id=f"fail-{i}",
                        reason_code="test_failure",
                    ),
                    now_ms=fixture.now[0],
                )

            summary = svc.incidents.inspect_status(support_reference=support_ref)
            summary_dict = summary.to_dict()
            assert summary_dict["denialCount15m"] == 5
            assert summary_dict["denialSpikeAlert"] is True
            assert summary_dict["failureCount15m"] == 3
            assert summary_dict["failureSpikeAlert"] is True
            assert summary_dict["availableArtifactCount"] == 1
            assert len(summary_dict["operations"]) == 1
            op_view = summary_dict["operations"][0]
            assert op_view["supportReference"] == support_ref
            # Strict sanitization: no totals, filenames, selections, or PII fields.
            forbidden_keys = {
                "moneySummary",
                "money_summary",
                "selectedDatasets",
                "datasets",
                "filename",
                "email",
                "initiatingMemberId",
                "artifactHandle",
            }
            assert not (forbidden_keys & set(op_view.keys()))
            assert "100 Main St" not in str(summary_dict)

            # Suspend admissions -> new export admission rejected with 503.
            sus = svc.incidents.execute_action(
                AdminIncidentActionRequest(
                    action="suspend",
                    actor_id="admin:sec-ops",
                    reason_code="inc_spool_containment",
                )
            )
            assert sus.applied is True
            assert sus.admissions_suspended is True

            blocked_ch = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/challenges/generate",
                headers=headers,
                json={
                    "requestKey": "a13-blocked-during-suspend",
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                },
            )
            assert blocked_ch.status_code == 200
            blocked_ch_body = blocked_ch.json()
            blocked_grant = fixture.sign_recent_grant(
                challenge_id=blocked_ch_body["challengeId"],
                session_id=primary_sid,
                request_hash=blocked_ch_body["requestHash"],
            )
            prev = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/preview",
                headers=headers,
                json={"formatVersion": "1.0", "datasets": ["portfolio/properties"]},
            ).json()
            blocked_admit = client.post(
                EXPORTS_ROUTE_PREFIX,
                headers=headers,
                json={
                    "requestKey": "a13-blocked-during-suspend",
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                    "expectedSelectionDigest": prev["selectionDigest"],
                    "recentAuthGrant": blocked_grant.get_secret_value(),
                },
            )
            assert blocked_admit.status_code == 503
            assert blocked_admit.json()["code"] == "exports_suspended"

            # Invalidate artifact -> removes spool copy & frees reservation.
            inv = svc.incidents.execute_action(
                AdminIncidentActionRequest(
                    action="invalidate",
                    actor_id="admin:sec-ops",
                    reason_code="inc_pull_artifact",
                    operation_id=op_id,
                )
            )
            assert inv.applied is True
            assert inv.artifact_state == "invalidated"
            assert inv.cleaned_count == 1
            assert inv.reserved_bytes_after == 0

            # Retry cleanup is idempotent and audited.
            retried = svc.incidents.execute_action(
                AdminIncidentActionRequest(
                    action="retry_cleanup",
                    actor_id="admin:sec-ops",
                    reason_code="inc_verify_clean",
                )
            )
            assert retried.applied is True
            assert retried.deferred_count == 0
            assert retried.reserved_bytes_after == 0

            # Resume restores admissions.
            resumed = svc.incidents.execute_action(
                AdminIncidentActionRequest(
                    action="resume",
                    actor_id="admin:sec-ops",
                    reason_code="inc_resolved",
                )
            )
            assert resumed.applied is True
            assert resumed.admissions_suspended is False

            # Capacity >= 80% alert check.
            rt._capacity.reserve_bytes(  # noqa: SLF001
                "synthetic-big-op", int(summary.spool_budget_bytes * 0.85)
            )
            cap_summary = svc.incidents.inspect_status()
            assert cap_summary.capacity_alert_active is True
            # Retry cleanup reclaims orphaned reservation for nonexistent op.
            svc.incidents.execute_action(
                AdminIncidentActionRequest(
                    action="retry_cleanup",
                    actor_id="admin:sec-ops",
                    reason_code="inc_reclaim_orphan",
                )
            )
            assert svc.incidents.inspect_status().capacity_alert_active is False
    finally:
        app.state.hosted_exports_runtime.shutdown()
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)


def test_admin_http_router_and_unix_identity_relay_end_to_end(tmp_path: Path) -> None:
    """Real Admin HTTP router -> IdentityRelay over Unix socket -> Operator DestinationDispatch."""
    op_dir = tmp_path / "op"
    op_dir.mkdir()
    op_app, fixture, listener, sock_dir, serve_identity = _build_hosted_test_app(
        op_dir, recovery_mode=False
    )
    sock_path = Path(listener.getsockname()).resolve()
    origin = fixture.binding.target_origin
    primary_sid, primary_tok, primary_csrf = fixture.seed_session(
        fixture.primary_member_id, "sub-primary"
    )
    primary_headers = {
        "Origin": origin,
        "Cookie": f"{COOKIE_NAME}={primary_tok}",
        "X-EPM-CSRF": primary_csrf,
    }

    # Build Admin control DB + router wired through real IdentityRelay -> Operator listener.
    admin_db = tmp_path / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=application_root())
    admin_engine = create_sqlite_engine(admin_db)
    with admin_engine.begin() as conn:
        bind_deployment(
            conn,
            DeploymentMetadata(
                deployment_id=fixture.binding.deployment_id,
                public_base_domain="epmdemo.xyz",
                login_origin=CENTRAL_ORIGIN,
                registry_generation=1,
                created_at=fixture.now[0],
            ),
            application_directory=application_root(),
        )
        policy, _ = bootstrap_pilot_v1_policy(
            conn, created_at=fixture.now[0], application_directory=application_root()
        )
        rel_id = str(uuid4())
        dig = "a" * 64
        conn.execute(
            text(
                "INSERT INTO main.qualified_releases ("
                "release_id, component, artifact_kind, artifact_digest, artifact_ref, "
                "compatibility_manifest_ref, compatibility_manifest_sha256, "
                "business_schema_revision, access_schema_revision, recovery_schema_revision, "
                "qualification_ref, state, qualified_at, revision"
                ") VALUES ("
                ":rid, 'operator', 'oci_image', :dig, :ref, "
                "'manifest-v1', :dig, '0001_initial', 'access_0001', 'recovery_0001', "
                "'qual-1', 'qualified', :now, 1)"
            ),
            {"rid": rel_id, "dig": dig, "ref": "operator-image:v1", "now": fixture.now[0]},
        )
        conn.execute(
            text(
                "INSERT INTO main.operators ("
                "operator_id, workspace_id, display_name, invited_email, email_key, "
                "workspace_slug, issuer, subject, desired_policy_id, desired_access, "
                "setup_state, support_contact, access_epoch, revision, created_at, updated_at"
                ") VALUES ("
                ":op, :ws, 'Alpha', 'owner@example.test', 'firebase:pilot0:owner@example.test', "
                "'alpha', 'firebase:pilot0', 'sub-primary', :pid, 'enabled', "
                "'active', 'support@example.test', :epoch, 1, :now, :now)"
            ),
            {
                "op": fixture.op_id,
                "ws": fixture.ws_id,
                "pid": policy.policy_id,
                "epoch": fixture.binding.access_epoch,
                "now": fixture.now[0],
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.component_deployments ("
                "component_deployment_id, deployment_id, component, scope_kind, "
                "operator_id, workspace_id, desired_release_id, state, revision"
                ") VALUES ("
                ":cid, :dep, 'operator', 'workspace', :op, :ws, :rid, 'pending', 1)"
            ),
            {
                "cid": str(uuid4()),
                "dep": fixture.binding.deployment_id,
                "op": fixture.op_id,
                "ws": fixture.ws_id,
                "rid": rel_id,
            },
        )

    class _RegistryStub:
        def resolve_identity_source(self, dep_id, scope, epoch):
            assert dep_id == fixture.binding.deployment_id
            assert scope == fixture.binding.scope
            assert epoch == fixture.binding.access_epoch
            return type("Ep", (), {"path": sock_path, "uid": os.getuid()})()

    relay_dispatch = IdentityRelay(_RegistryStub())

    class _DirectRelayAdapter:
        def inspect_exports(self, op_id, ws_id, epoch, *, support_reference=None):
            assert (op_id, ws_id, epoch) == (
                fixture.op_id,
                fixture.ws_id,
                fixture.binding.access_epoch,
            )
            return relay_dispatch(
                InspectExports(binding=fixture.binding, support_reference=support_reference),
                deadline=time.monotonic() + 5.0,
            )

        def execute_exports_incident_action(self, op_id, ws_id, epoch, **kwargs):
            assert (op_id, ws_id, epoch) == (
                fixture.op_id,
                fixture.ws_id,
                fixture.binding.access_epoch,
            )
            return relay_dispatch(
                ExecuteExportsIncidentAction(binding=fixture.binding, **kwargs),
                deadline=time.monotonic() + 5.0,
            )

    control = AdminControlService(
        admin_engine,
        issuer="firebase:pilot0",
        clock=lambda: fixture.now[0],
        application_directory=application_root(),
        integrity_relay=_DirectRelayAdapter(),
    )

    admin_principal_id = str(uuid4())
    admin_session_id = str(uuid4())

    class _AdminSessionsStub:
        def authenticate(self, _cookie, *, sensitive=False):
            return type(
                "Sess",
                (),
                {
                    "principal_id": admin_principal_id,
                    "managed_session_id": admin_session_id,
                    "mfa_verified_at": fixture.now[0],
                },
            )()

        def csrf_token(self, _cookie):
            return "admin-csrf-ok"

    async def _read_body(req):
        return await req.json()

    admin_app = FastAPI()
    admin_app.include_router(
        build_admin_lite_router(
            control,
            _AdminSessionsStub(),  # type: ignore[arg-type]
            read_cookie=lambda _req, _name: "admin-cookie",
            read_body=_read_body,
        )
    )

    try:
        # Start Operator's real Unix identity listener in background loop via lifespan.
        op_app.router.lifespan_context = lambda _a: serve_identity()
        with (
            TestClient(op_app, base_url=origin) as op_client,
            TestClient(admin_app, base_url="https://admin.example.test") as admin_client,
        ):
            # 1. Inspect untouched workspace -> returns empty summary WITHOUT creating exports.sqlite.
            exports_rt = op_app.state.hosted_exports_runtime
            assert exports_rt.has_existing_store() is False
            r_empty = admin_client.get(f"/api/admin/operators/{fixture.op_id}/exports")
            assert r_empty.status_code == 200, r_empty.text
            assert r_empty.json()["operations"] == []
            assert exports_rt.has_existing_store() is False

            # 2. Run an export as Primary.
            admitted = _admit_hosted_export(
                op_client, fixture, primary_sid, primary_headers, request_key="a13-relay-key-0001"
            )
            op_id = admitted["operationId"]
            _wait_terminal(op_client, op_id, primary_headers)
            support_ref = op_id[:12].upper()

            # 3. Admin inspects by support reference over Unix socket relay.
            r_status = admin_client.get(
                f"/api/admin/operators/{fixture.op_id}/exports",
                params={"support_reference": support_ref},
            )
            assert r_status.status_code == 200, r_status.text
            body = r_status.json()
            assert body["availableArtifactCount"] == 1
            assert len(body["operations"]) == 1
            assert body["operations"][0]["operationId"] == op_id

            # 4. Missing operationId, invalid reasonCode, or wildcard support_reference -> 400.
            r_bad_ref = admin_client.get(
                f"/api/admin/operators/{fixture.op_id}/exports",
                params={"support_reference": "%"},
            )
            assert r_bad_ref.status_code == 400
            assert r_bad_ref.json()["code"] == "invalid_support_reference"

            r_bad_reason = admin_client.post(
                f"/api/admin/operators/{fixture.op_id}/exports/actions",
                headers={"X-CSRF-Token": "admin-csrf-ok"},
                json={"action": "suspend", "reasonCode": "inc_2026_spool:1"},
            )
            assert r_bad_reason.status_code == 400
            assert r_bad_reason.json()["code"] == "reason_required"

            r_bad = admin_client.post(
                f"/api/admin/operators/{fixture.op_id}/exports/actions",
                headers={"X-CSRF-Token": "admin-csrf-ok"},
                json={"action": "invalidate", "reasonCode": "inc_no_op"},
            )
            assert r_bad.status_code == 400

            # 4b. A13-05: Cancel on an already-complete operation returns 409 applied=False.
            r_noop_cancel = admin_client.post(
                f"/api/admin/operators/{fixture.op_id}/exports/actions",
                headers={"X-CSRF-Token": "admin-csrf-ok"},
                json={
                    "action": "cancel",
                    "operationId": op_id,
                    "reasonCode": "inc_late_cancel",
                },
            )
            assert r_noop_cancel.status_code == 409, r_noop_cancel.text
            assert r_noop_cancel.json()["applied"] is False
            assert r_noop_cancel.json()["errorCode"] == "operation_not_pending"

            # 5. Admin invalidates artifact -> 200 + recorded in admin_audit.
            r_inv = admin_client.post(
                f"/api/admin/operators/{fixture.op_id}/exports/actions",
                headers={"X-CSRF-Token": "admin-csrf-ok"},
                json={
                    "action": "invalidate",
                    "operationId": op_id,
                    "reasonCode": "inc_admin_relay_test",
                },
            )
            assert r_inv.status_code == 200, r_inv.text
            assert r_inv.json()["applied"] is True
            assert r_inv.json()["artifactState"] == "invalidated"

            # 5b. A13-05: Repeating invalidate on already-invalidated artifact -> 409 applied=False.
            r_inv_again = admin_client.post(
                f"/api/admin/operators/{fixture.op_id}/exports/actions",
                headers={"X-CSRF-Token": "admin-csrf-ok"},
                json={
                    "action": "invalidate",
                    "operationId": op_id,
                    "reasonCode": "inc_repeat_invalidate",
                },
            )
            assert r_inv_again.status_code == 409, r_inv_again.text
            assert r_inv_again.json()["applied"] is False
            assert r_inv_again.json()["errorCode"] == "artifact_not_available"

            with admin_engine.connect() as conn:
                audit_rows = conn.execute(
                    text(
                        "SELECT action, operator_id, safe_facts_json FROM main.admin_audit "
                        "WHERE action = 'csv_export_invalidate'"
                    )
                ).fetchall()
            assert len(audit_rows) == 2
            assert audit_rows[0][0] == "csv_export_invalidate"
            assert audit_rows[0][1] == fixture.op_id
            assert op_id in str(audit_rows[0][2])
    finally:
        op_app.state.hosted_exports_runtime.shutdown()
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        admin_engine.dispose()


def test_revocation_matrix_single_session_vs_member_vs_transfer_vs_lifecycle(
    tmp_path: Path,
) -> None:
    """Verify single-session sign-out, sign-out everywhere, Primary transfer & workspace disable."""
    app, fixture, listener, sock_dir, _serve = _build_hosted_test_app(tmp_path, recovery_mode=False)
    origin = fixture.binding.target_origin
    sid1, tok1, csrf1 = fixture.seed_session(fixture.primary_member_id, "sub-primary")
    sid2, tok2, csrf2 = fixture.seed_session(fixture.primary_member_id, "sub-primary")
    h1 = {"Origin": origin, "Cookie": f"{COOKIE_NAME}={tok1}", "X-EPM-CSRF": csrf1}
    h2 = {"Origin": origin, "Cookie": f"{COOKIE_NAME}={tok2}", "X-EPM-CSRF": csrf2}

    try:
        with TestClient(app, base_url=origin) as client:
            # Generate an export in session 1.
            admitted = _admit_hosted_export(
                client, fixture, sid1, h1, request_key="a13-revocation-0001"
            )
            op_id = admitted["operationId"]
            _wait_terminal(client, op_id, h1)

            rt = app.state.hosted_exports_runtime
            svc = rt.get_service()
            op = svc._store.get_operation(fixture.ws_id, op_id, now_ms=fixture.now[0])  # noqa: SLF001
            assert op is not None

            # Open an active download stream bound to session 1.
            stream_s1 = svc.delivery.open_download_stream(
                StreamOpenContext(
                    workspace_id=fixture.ws_id,
                    operation=op,
                    principal=ExportAuthPrincipal(
                        mode="hosted",
                        role="primary",
                        workspace_id=fixture.ws_id,
                        workspace_generation=fixture.binding.resource_generation,
                        member_id=fixture.primary_member_id,
                        authority_revision=op.authority_revision,
                        session_id=sid1,
                        actor_kind=ExportActorKind.PRIMARY,
                    ),
                    check_still_authorized=lambda: None,
                    now_ms_fn=lambda: fixture.now[0],
                )
            )

            # 1. Ordinary single-session sign-out of session 1 via SourceLifecycle:
            #    - revokes sid1 grants/receipts & aborts sid1 stream
            #    - leaves artifact AVAILABLE for session 2!
            lifecycle = app.state.hosted_source_lifecycle
            with fixture.access_engine.connect() as conn:
                current_rev = int(
                    conn.execute(
                        text("SELECT revision FROM main.access_meta WHERE id=1")
                    ).scalar_one()
                )
            intent = CommandIntent(
                deployment_id=fixture.binding.deployment_id,
                scope=fixture.binding.scope,
                access_epoch=fixture.binding.access_epoch,
                expected_revision=current_rev,
                kind="revoke",
                payload=Revoke(
                    all_devices=False,
                    session_reference=sid1,
                    member_id=fixture.primary_member_id,
                ),
            )
            cmd = SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key=str(uuid4()),
                request_hash=semantic_hash(intent),
                intent=intent,
            )
            lifecycle.execute(
                ServiceAuthority(
                    deployment_id=fixture.binding.deployment_id,
                    scope=fixture.binding.scope,
                    service="source",
                    authenticated_channel_ref="test",
                ),
                cmd,
                cookie=tok1,
                csrf=csrf1,
            )
            with pytest.raises(ExportStreamAbortedError) as abort_exc:
                list(stream_s1.chunks)
            assert abort_exc.value.code == "session_revoked"
            stream_s1.chunks.close()

            # Session 2 still sees the artifact as available!
            status_s2 = client.get(f"{EXPORTS_ROUTE_PREFIX}/{op_id}", headers=h2)
            assert status_s2.status_code == 200
            assert status_s2.json()["artifactState"] == "available"

            # 2. TeamService Primary ownership transfer (even with revoke_outgoing_other_sessions=False)
            #    MUST revoke outgoing Primary's export grants/receipts & invalidate outgoing artifacts.
            admin_mid = fixture.seed_member(
                "administrator", "sub-admin", "admin@example.test", "Admin"
            )
            admin_sid, admin_tok, admin_csrf = fixture.seed_session(admin_mid, "sub-admin")
            team = app.state.hosted_team_service
            _, _, primary_actor = team.sessions.authorize_member_with_restore(tok2, write=False)
            begin_init = team.begin_initiate_primary_transfer(
                primary_actor, tok2, csrf2, to_member_id=admin_mid
            )
            init_grant = fixture.sign_recent_grant(
                challenge_id=begin_init["challengeId"],
                session_id=sid2,
                request_hash=_transfer_initiate_hash(fixture.op_id, admin_mid),
            )
            initiated = team.initiate_primary_transfer(
                primary_actor,
                tok2,
                csrf2,
                InitiateTransferInput(
                    to_member_id=admin_mid,
                    challenge_id=begin_init["challengeId"],
                    recent_auth_grant=init_grant,
                    idempotency_key=str(uuid4()),
                ),
            )
            transfer_id = initiated["transferId"]
            _, _, admin_actor = team.sessions.authorize_member_with_restore(admin_tok, write=False)
            begin_acc = team.begin_accept_primary_transfer(
                admin_actor, admin_tok, admin_csrf, transfer_id
            )
            acc_grant = fixture.sign_recent_grant(
                challenge_id=begin_acc["challengeId"],
                session_id=admin_sid,
                request_hash=_transfer_complete_hash(fixture.op_id, transfer_id),
                subject="sub-admin",
            )
            team.accept_primary_transfer(
                admin_actor,
                admin_tok,
                admin_csrf,
                AcceptTransferInput(
                    transfer_id=transfer_id,
                    challenge_id=begin_acc["challengeId"],
                    recent_auth_grant=acc_grant,
                    revoke_outgoing_other_sessions=False,
                    idempotency_key=str(uuid4()),
                ),
            )
            after_transfer = svc._store.get_operation(  # noqa: SLF001
                fixture.ws_id, op_id, now_ms=fixture.now[0]
            )
            assert after_transfer is not None
            assert after_transfer.artifact_state == ArtifactState.INVALIDATED
            assert after_transfer.reason_code == "primary_transferred"
            # Verify all outgoing Primary download grants/receipts are revoked in access.sqlite.
            with fixture.access_engine.connect() as conn:
                unrevoked_receipts = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM main.export_admission_receipts "
                        "WHERE member_id=:mid AND revoked_at IS NULL"
                    ),
                    {"mid": fixture.primary_member_id},
                ).scalar_one()
                unrevoked_grants = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM main.export_download_grants "
                        "WHERE member_id=:mid AND revoked_at IS NULL"
                    ),
                    {"mid": fixture.primary_member_id},
                ).scalar_one()
            assert unrevoked_receipts == 0
            assert unrevoked_grants == 0

            # 3. A13-01 & A13-03: Workspace disable fences active/available artifacts & revokes
            #    tokens atomically WITHOUT drifting export_meta.workspace_generation ahead of
            #    access_meta.restore_generation, so re-enable + new exports work cleanly.
            fixture.binding = fixture.binding.model_copy(update={"subject": "sub-admin"})
            admin_headers = {
                "Origin": origin,
                "Cookie": f"{COOKIE_NAME}={admin_tok}",
                "X-EPM-CSRF": admin_csrf,
            }
            op2 = _admit_hosted_export(
                client,
                fixture,
                admin_sid,
                admin_headers,
                request_key="a13-before-disable-0001",
                subject="sub-admin",
            )
            _wait_terminal(client, op2["operationId"], admin_headers)

            gen_before = svc._store.get_meta(fixture.ws_id).workspace_generation  # noqa: SLF001
            with fixture.access_engine.connect() as conn:
                rev_now = int(
                    conn.execute(
                        text("SELECT revision FROM main.access_meta WHERE id=1")
                    ).scalar_one()
                )
            disable_intent = CommandIntent(
                deployment_id=fixture.binding.deployment_id,
                scope=fixture.binding.scope,
                access_epoch=fixture.binding.access_epoch,
                expected_revision=rev_now,
                kind="disable",
                payload=Disable(reason="incident_disable_test"),
            )
            lifecycle.execute(
                ServiceAuthority(
                    deployment_id=fixture.binding.deployment_id,
                    scope=fixture.binding.scope,
                    service="admin",
                    authenticated_channel_ref="test",
                ),
                SourceCommand(
                    operation_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                    request_hash=semantic_hash(disable_intent),
                    intent=disable_intent,
                ),
            )
            # Generation stayed synchronized with access_meta.restore_generation (1)!
            assert svc._store.get_meta(fixture.ws_id).workspace_generation == gen_before  # noqa: SLF001
            op2_after = svc._store.get_operation(  # noqa: SLF001
                fixture.ws_id, op2["operationId"], now_ms=fixture.now[0]
            )
            assert op2_after is not None
            assert op2_after.artifact_state == ArtifactState.INVALIDATED
            with fixture.access_engine.connect() as conn:
                assert (
                    conn.execute(
                        text(
                            "SELECT COUNT(*) FROM main.export_admission_receipts "
                            "WHERE revoked_at IS NULL"
                        )
                    ).scalar_one()
                    == 0
                )
                assert (
                    conn.execute(
                        text(
                            "SELECT COUNT(*) FROM main.export_download_grants "
                            "WHERE revoked_at IS NULL"
                        )
                    ).scalar_one()
                    == 0
                )

            # Re-enable workspace -> new Primary (admin_mid) can immediately run a fresh export
            # without 409 stale_workspace_generation!
            with fixture.access_engine.connect() as conn:
                rev_after_disable = int(
                    conn.execute(
                        text("SELECT revision FROM main.access_meta WHERE id=1")
                    ).scalar_one()
                )
            enable_intent = CommandIntent(
                deployment_id=fixture.binding.deployment_id,
                scope=fixture.binding.scope,
                access_epoch=fixture.binding.access_epoch,
                expected_revision=rev_after_disable,
                kind="enable",
                payload=Enable(readiness_proof_ref="ready-after-disable"),
            )

            class _AllowEnableProof:
                def verify(self, cmd, bnd):
                    return LifecycleProof(
                        binding=bnd,
                        request_hash=cmd.request_hash,
                        expires_at=fixture.now[0] + 60_000,
                        email_key="identity-epmdemo-v1:admin@example.test",
                    )

            lifecycle.proof_owner = _AllowEnableProof()
            lifecycle.execute(
                ServiceAuthority(
                    deployment_id=fixture.binding.deployment_id,
                    scope=fixture.binding.scope,
                    service="admin",
                    authenticated_channel_ref="test",
                ),
                SourceCommand(
                    operation_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                    request_hash=semantic_hash(enable_intent),
                    intent=enable_intent,
                ),
            )
            fixture.now[0] += 100
            new_sid, new_tok, new_csrf = _seed_live_session(fixture, admin_mid, "sub-admin")
            new_headers = {
                "Origin": origin,
                "Cookie": f"{COOKIE_NAME}={new_tok}",
                "X-EPM-CSRF": new_csrf,
            }
            op3 = _admit_hosted_export(
                client,
                fixture,
                new_sid,
                new_headers,
                request_key="a13-after-reenable-0001",
                subject="sub-admin",
            )
            op3_done = _wait_terminal(client, op3["operationId"], new_headers)
            assert op3_done["lifecycleState"] == "complete"
            assert op3_done["artifactState"] == "available"

            # 4. A13-01: maintenance_fence -> drain -> verify_restore_binding increments
            #    restore_generation to 2 while resource_generation stays 1 -> exports.sqlite
            #    syncs to 2, restart reconciliation succeeds, and a subsequent export completes!
            restore_op_id = str(uuid4())
            with fixture.access_engine.connect() as conn:
                rev_before_fence = int(
                    conn.execute(
                        text("SELECT revision FROM main.access_meta WHERE id=1")
                    ).scalar_one()
                )
            fence_intent = CommandIntent(
                deployment_id=fixture.binding.deployment_id,
                scope=fixture.binding.scope,
                access_epoch=fixture.binding.access_epoch,
                expected_revision=rev_before_fence,
                kind="maintenance_fence",
                payload=MaintenanceFence(maintenance_id=restore_op_id),
            )
            lifecycle.execute(
                ServiceAuthority(
                    deployment_id=fixture.binding.deployment_id,
                    scope=fixture.binding.scope,
                    service="admin",
                    authenticated_channel_ref="test",
                ),
                SourceCommand(
                    operation_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                    request_hash=semantic_hash(fence_intent),
                    intent=fence_intent,
                ),
            )
            with fixture.access_engine.connect() as conn:
                rev_before_drain = int(
                    conn.execute(
                        text("SELECT revision FROM main.access_meta WHERE id=1")
                    ).scalar_one()
                )
            drain_intent = CommandIntent(
                deployment_id=fixture.binding.deployment_id,
                scope=fixture.binding.scope,
                access_epoch=fixture.binding.access_epoch,
                expected_revision=rev_before_drain,
                kind="drain",
                payload=Drain(maintenance_id=restore_op_id),
            )
            lifecycle.execute(
                ServiceAuthority(
                    deployment_id=fixture.binding.deployment_id,
                    scope=fixture.binding.scope,
                    service="admin",
                    authenticated_channel_ref="test",
                ),
                SourceCommand(
                    operation_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                    request_hash=semantic_hash(drain_intent),
                    intent=drain_intent,
                ),
            )
            # Drain fences op3 without bumping export_meta.workspace_generation.
            assert svc._store.get_meta(fixture.ws_id).workspace_generation == 1  # noqa: SLF001

            with fixture.access_engine.connect() as conn:
                rev_before_restore = int(
                    conn.execute(
                        text("SELECT revision FROM main.access_meta WHERE id=1")
                    ).scalar_one()
                )
            new_epoch = fixture.binding.access_epoch + 1
            restore_intent = CommandIntent(
                deployment_id=fixture.binding.deployment_id,
                scope=fixture.binding.scope,
                access_epoch=new_epoch,
                expected_revision=rev_before_restore,
                kind="verify_restore_binding",
                payload=VerifyRestoreBinding(
                    point_id=str(uuid4()),
                    restore_operation_id=restore_op_id,
                ),
            )
            lifecycle.execute(
                ServiceAuthority(
                    deployment_id=fixture.binding.deployment_id,
                    scope=fixture.binding.scope,
                    service="operator_recovery",
                    authenticated_channel_ref="test",
                ),
                SourceCommand(
                    operation_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                    request_hash=semantic_hash(restore_intent),
                    intent=restore_intent,
                ),
            )
            fixture.binding = fixture.binding.model_copy(update={"access_epoch": new_epoch})
            assert svc._store.get_meta(fixture.ws_id).workspace_generation == 2  # noqa: SLF001
            # Simulate container restart: shutdown & re-run startup reconciliation cleanly.
            rt.shutdown()
            rt.reconcile_if_existing()
            fixture.now[0] += 100
            post_restore_sid, post_restore_tok, post_restore_csrf = _seed_live_session(
                fixture, admin_mid, "sub-admin"
            )
            post_restore_headers = {
                "Origin": origin,
                "Cookie": f"{COOKIE_NAME}={post_restore_tok}",
                "X-EPM-CSRF": post_restore_csrf,
            }
            op4 = _admit_hosted_export(
                client,
                fixture,
                post_restore_sid,
                post_restore_headers,
                request_key="a13-after-restore-gen2",
                subject="sub-admin",
            )
            op4_done = _wait_terminal(client, op4["operationId"], post_restore_headers)
            assert op4_done["lifecycleState"] == "complete"
            assert op4_done["artifactState"] == "available"
    finally:
        app.state.hosted_exports_runtime.shutdown()
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)


def test_admin_cancel_unstarted_queued_and_exact_live_counts_beyond_50_rows(
    tmp_path: Path,
) -> None:
    """A13-04 & A13-05: Direct queued->canceled releases slot/bytes; exact COUNT(*) past 50 rows."""
    app, fixture, listener, sock_dir, _serve = _build_hosted_test_app(tmp_path, recovery_mode=False)
    origin = fixture.binding.target_origin
    sid, tok, csrf = fixture.seed_session(fixture.primary_member_id, "sub-primary")
    headers = {"Origin": origin, "Cookie": f"{COOKIE_NAME}={tok}", "X-EPM-CSRF": csrf}
    try:
        with TestClient(app, base_url=origin) as client:
            rt = app.state.hosted_exports_runtime
            svc = rt.get_service()
            # 1. Create one available archive.
            op1 = _admit_hosted_export(
                client, fixture, sid, headers, request_key="a13-old-available-0001"
            )
            _wait_terminal(client, op1["operationId"], headers)

            # 2. Seed 55 newer failed operations directly in exports.sqlite so op1 falls past row 50.
            from app.modules.exports.domain.lifecycle import DatasetExecutionStatus
            from app.modules.exports.infrastructure.store_models import (
                AdmitOperationRequest,
                DatasetOutcomeUpdate,
                FailOperationRequest,
            )

            plan = svc._registry.plan_selection(  # noqa: SLF001
                ["portfolio/properties"], disclosures=DisclosureOptions()
            )
            for idx in range(55):
                ts = fixture.now[0] + idx + 1
                admitted = svc._store.admit_operation(  # noqa: SLF001
                    AdmitOperationRequest(
                        workspace_id=fixture.ws_id,
                        workspace_generation=1,
                        initiating_member_id=fixture.primary_member_id,
                        authority_revision=1,
                        raw_request_key=f"burst-fail-{idx:03d}",
                        plan=plan,
                        reserved_bytes=0,
                        actor_kind=ExportActorKind.PRIMARY,
                    ),
                    now_ms=ts,
                )
                svc._store.finalize_failed(  # noqa: SLF001
                    fixture.ws_id,
                    FailOperationRequest(
                        operation_id=admitted.operation.operation_id,
                        reason_code="synthetic_burst_fail",
                        dataset_updates=(
                            DatasetOutcomeUpdate(
                                dataset_key="portfolio/properties",
                                outcome_status=DatasetExecutionStatus.FAILED,
                                row_count=None,
                                reason_code="synthetic_burst_fail",
                            ),
                        ),
                        release_reservation=True,
                    ),
                    now_ms=ts,
                )

            # A13-04: Exact workspace-wide SQL COUNT(*) still sees availableArtifactCount == 1.
            summary = svc.incidents.inspect_status()
            assert summary.available_artifact_count == 1
            assert summary.active_operation_count == 0

            # 3. A13-05: Insert an unstarted queued job (no worker running) with a host reservation.
            baseline_reserved = rt._capacity.committed_bytes()  # noqa: SLF001
            fixture.now[0] += 100
            queued_admit = svc._store.admit_operation(  # noqa: SLF001
                AdmitOperationRequest(
                    workspace_id=fixture.ws_id,
                    workspace_generation=1,
                    initiating_member_id=fixture.primary_member_id,
                    authority_revision=1,
                    raw_request_key="unstarted-queued-job-001",
                    plan=plan,
                    reserved_bytes=1_048_576,
                    actor_kind=ExportActorKind.PRIMARY,
                ),
                now_ms=fixture.now[0],
            )
            queued_op_id = queued_admit.operation.operation_id
            rt._capacity.reserve_bytes(queued_op_id, 1_048_576)  # noqa: SLF001
            assert svc.incidents.inspect_status().active_operation_count == 1

            # Admin cancel transitions unstarted queued -> canceled directly & releases slot/bytes!
            res = svc.incidents.execute_action(
                AdminIncidentActionRequest(
                    action="cancel",
                    actor_id="admin:sec-ops",
                    reason_code="inc_cancel_unstarted",
                    operation_id=queued_op_id,
                )
            )
            assert res.applied is True
            assert res.lifecycle_state == "canceled"
            assert res.reserved_bytes_after == baseline_reserved
            assert svc.incidents.inspect_status().active_operation_count == 0

            # A13-03: Even if post-commit hook raises, SourceLifecycle.disable still commits & succeeds.
            def _broken_fence(*_args, **_kwargs):
                raise RuntimeError("simulated export store outage")

            rt.fence_workspace_operations = _broken_fence  # type: ignore[method-assign]
            lifecycle = app.state.hosted_source_lifecycle
            with fixture.access_engine.connect() as conn:
                rev_now = int(
                    conn.execute(
                        text("SELECT revision FROM main.access_meta WHERE id=1")
                    ).scalar_one()
                )
            disable_intent = CommandIntent(
                deployment_id=fixture.binding.deployment_id,
                scope=fixture.binding.scope,
                access_epoch=fixture.binding.access_epoch,
                expected_revision=rev_now,
                kind="disable",
                payload=Disable(reason="hook_isolation_check"),
            )
            outcome = lifecycle.execute(
                ServiceAuthority(
                    deployment_id=fixture.binding.deployment_id,
                    scope=fixture.binding.scope,
                    service="admin",
                    authenticated_channel_ref="test",
                ),
                SourceCommand(
                    operation_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                    request_hash=semantic_hash(disable_intent),
                    intent=disable_intent,
                ),
            )
            assert outcome.state.value == "succeeded"
            with fixture.access_engine.connect() as conn:
                assert (
                    conn.execute(
                        text(
                            "SELECT COUNT(*) FROM main.export_admission_receipts "
                            "WHERE revoked_at IS NULL"
                        )
                    ).scalar_one()
                    == 0
                )
    finally:
        app.state.hosted_exports_runtime.shutdown()
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)


def test_periodic_sweep_expires_and_cleans_artifacts(tmp_path: Path) -> None:
    """Periodic sweep is a no-op without exports.sqlite and sweeps/cleans expired artifacts."""
    app, fixture, listener, sock_dir, _serve = _build_hosted_test_app(tmp_path, recovery_mode=False)
    origin = fixture.binding.target_origin
    sid, tok, csrf = fixture.seed_session(fixture.primary_member_id, "sub-primary")
    headers = {"Origin": origin, "Cookie": f"{COOKIE_NAME}={tok}", "X-EPM-CSRF": csrf}
    try:
        with TestClient(app, base_url=origin) as client:
            rt = app.state.hosted_exports_runtime
            assert rt.run_periodic_sweep_if_existing() == (0, 0)
            assert rt.has_existing_store() is False

            admitted = _admit_hosted_export(
                client, fixture, sid, headers, request_key="a13-sweep-key-0001"
            )
            op_id = admitted["operationId"]
            _wait_terminal(client, op_id, headers)

            # Advance clock past 15-minute absolute TTL.
            fixture.now[0] += 16 * 60 * 1000
            cleaned, deferred = rt.run_periodic_sweep_if_existing()
            assert cleaned == 1
            assert deferred == 0

            svc = rt.get_service()
            after = svc._store.get_operation(fixture.ws_id, op_id, now_ms=fixture.now[0])  # noqa: SLF001
            assert after is not None
            assert after.artifact_state == ArtifactState.EXPIRED
            assert after.artifact_cleaned_at is not None
            assert rt._capacity.committed_bytes() == 0  # noqa: SLF001
    finally:
        app.state.hosted_exports_runtime.shutdown()
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)


def test_backup_and_restore_strictly_exclude_csv_export_artifacts_and_store(tmp_path: Path) -> None:
    """Verify .epmb backup never packages .csv-exports/, exports.sqlite, spool.key or export_*."""
    assert "exports.sqlite" in _FORBIDDEN_ARCHIVE_FILENAMES
    assert "spool.key" in _FORBIDDEN_ARCHIVE_FILENAMES
    for table in ("export_operations", "export_datasets", "export_events", "export_meta"):
        assert table in _FORBIDDEN_EXPORT_TABLES

    ws_root = tmp_path / "ws"
    cfg, db_path, _ws_id = _init_standalone_workspace(ws_root)

    # Create a real CSV export inside ws_root/.csv-exports (exports.sqlite + spool.key + spool).
    from app.modules.exports.infrastructure.runtime_factory import (
        ExportsRuntimeConfig,
        LazyWorkspaceExportsRuntime,
    )

    class _RtStub:
        ready = True
        can_write = True
        degraded_modules: dict = {}

    exports_root = ws_root / ".csv-exports"
    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=db_path,
            exports_root=exports_root,
            runtime=_RtStub(),
            workspace_display_name_reader=lambda: "Backup Exclusion Test",
        )
    )
    try:
        svc = rt.get_service()
        op = svc.admit_export(
            AdmitExportInput(
                raw_request_key="a13-backup-exclusion-0001",
                selected_datasets=["portfolio/properties"],
                disclosures=DisclosureOptions(),
                sensitive_acknowledged=False,
            ),
            ExportRequestCredentials(local_confirmed=True),
        )
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            detail = svc.get_operation(op.operation_id, ExportRequestCredentials())
            if detail.operation.lifecycle_state == ExportJobState.COMPLETE:
                break
            time.sleep(0.05)
        assert (exports_root / "exports.sqlite").is_file()
        assert (exports_root / "spool.key").is_file()
    finally:
        rt.shutdown()

    # Run a full encrypted .epmb backup and inspect every entry inside the decrypted inner archive.
    from app.bootstrap.api import create_app

    app = create_app(cfg)
    backups: BackupService = app.state.backup_service
    with TestClient(app):
        backup_out = tmp_path / "workspace.epmb"
        result = backups.create_backup("TestPassphrase!2026", output_path=backup_out)
        assert result.archive_path.is_file()

        decrypted_zip_path = tmp_path / "decrypted.zip"
        decrypt_archive_to_zip(result.archive_path, "TestPassphrase!2026", decrypted_zip_path)
        with zipfile.ZipFile(decrypted_zip_path) as zf:
            names = zf.namelist()
        assert not any(
            "csv-exports" in name or "exports.sqlite" in name or "spool.key" in name
            for name in names
        )
        assert "workspace/database/property-management.sqlite" in names

        # Restore into a clean directory and verify zero export files are resurrected.
        restored_root = tmp_path / "restored"
        backups.restore(
            result.archive_path,
            "TestPassphrase!2026",
            restored_root,
        )
        assert not (restored_root / ".csv-exports").exists()
        assert not list(restored_root.rglob("exports.sqlite"))
        assert not list(restored_root.rglob("spool.key"))
