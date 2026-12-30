"""Slice A11 tests: DATA-004 HTTP API (standalone & hosted), permission states & OpenAPI."""

from __future__ import annotations

import io
import json
from pathlib import Path
import time
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.bootstrap.api import create_app
from app.modules.exports.api.router import EXPORTS_ROUTE_PREFIX, build_exports_router
from app.modules.exports.application.authorization import (
    ExportAuthError,
    ExportAuthorizationService,
    ExportChallengeResult,
    ExportChallengeSpec,
    ExportRequestCredentials,
)
from app.modules.exports.infrastructure.hosted_auth import HostedExportAuthAdapter
from app.modules.exports.infrastructure.runtime_factory import (
    ExportsRuntimeConfig,
    LazyWorkspaceExportsRuntime,
)
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.domain.capabilities import Capability
from app.modules.hosted_access.infrastructure.source_sessions import InsufficientRoleError
from app.modules.workspace.application.service import WorkspaceService


def _init_standalone_workspace(tmp_path: Path) -> tuple[Path, Path]:
    ws_dir = tmp_path / "workspace"
    cfg_path = tmp_path / "local-config.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_dir)}), encoding="utf-8")
    svc = WorkspaceService.from_local_config(cfg_path)
    svc.initialize()
    return cfg_path, svc.paths.database


def _seed_property(db_path: Path) -> None:
    eng = create_engine(f"sqlite:///{db_path}")
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO properties ("
                    "id, display_name, address_line_1, city, region, postal_code, country_code, "
                    "time_zone, status, created_at, updated_at, property_type, inventory_layout, "
                    "property_revision"
                    ") VALUES ("
                    "'prop-a11-1', 'Oakwood Apartments', '100 Oak St', 'Austin', 'TX', '78701', "
                    "'US', 'America/Chicago', 'active', '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z', 'single_family_home', 'single_space', 1"
                    ")"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO spaces ("
                    "id, property_id, space_kind, display_name, normalized_name, status, "
                    "status_revision, created_at, updated_at"
                    ") VALUES ("
                    "'space-a11-1', 'prop-a11-1', 'whole_home', 'Main Home', 'main home', "
                    "'active', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'"
                    ")"
                )
            )
    finally:
        eng.dispose()


def _wait_for_terminal(client: TestClient, op_id: str, timeout_s: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last: dict = {}
    while time.monotonic() < deadline:
        resp = client.get(f"{EXPORTS_ROUTE_PREFIX}/{op_id}")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["lifecycleState"] in {"complete", "partial", "failed", "canceled", "interrupted"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Operation did not reach terminal state in time: {last}")


def test_openapi_includes_all_export_routes_without_touching_workspace(tmp_path: Path) -> None:
    ws_dir = tmp_path / "uninitialized-ws"
    cfg_path = tmp_path / "local-config.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_dir)}), encoding="utf-8")

    app = create_app(cfg_path)
    schema = app.openapi()
    paths = set(schema["paths"].keys())
    expected = {
        f"{EXPORTS_ROUTE_PREFIX}/catalog",
        f"{EXPORTS_ROUTE_PREFIX}/preview",
        f"{EXPORTS_ROUTE_PREFIX}/challenges/generate",
        EXPORTS_ROUTE_PREFIX,
        f"{EXPORTS_ROUTE_PREFIX}/by-key/{{request_key}}",
        f"{EXPORTS_ROUTE_PREFIX}/{{operation_id}}",
        f"{EXPORTS_ROUTE_PREFIX}/{{operation_id}}/cancel",
        f"{EXPORTS_ROUTE_PREFIX}/{{operation_id}}/challenges/download",
        f"{EXPORTS_ROUTE_PREFIX}/{{operation_id}}/download",
        f"{EXPORTS_ROUTE_PREFIX}/{{operation_id}}/artifact",
    }
    assert expected.issubset(paths)
    assert not (ws_dir / ".csv-exports").exists()


def test_standalone_full_slice_a11_lifecycle_preview_admit_download_delete(tmp_path: Path) -> None:
    cfg_path, db_path = _init_standalone_workspace(tmp_path)
    _seed_property(db_path)

    app = create_app(cfg_path)
    local_origin = "http://127.0.0.1:8000"
    with TestClient(
        app,
        base_url=local_origin,
        headers={"Origin": local_origin},
    ) as client:
        cat_resp = client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog")
        assert cat_resp.status_code == 200, cat_resp.text
        cat = cat_resp.json()
        assert cat["formatVersion"] == "1.0"
        assert cat["coverageScope"] == "core_records"
        assert cat["accessMode"] == "standalone"
        assert len(cat["outstandingMilestoneBCategories"]) >= 5
        assert cat["reusableSelection"] is None
        avail_cats = [c["key"] for c in cat["categories"] if c["available"]]
        assert avail_cats == ["portfolio", "people", "leases", "money"]

        # Preview with Portfolio + Leases verifies count estimates & dependency expansion.
        prev_resp = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/preview",
            json={
                "formatVersion": "1.0",
                "datasets": ["portfolio/properties", "leases/leases"],
                "disclosures": {"includePrivateNotes": False},
            },
        )
        assert prev_resp.status_code == 200, prev_resp.text
        prev = prev_resp.json()
        assert prev["estimatesAvailable"] is True
        prop_item = next(
            i for i in prev["selectedDatasets"] if i["datasetKey"] == "portfolio/properties"
        )
        assert prop_item["estimatedRows"] == 1
        req_keys = {i["datasetKey"] for i in prev["requiredDependencies"]}
        assert "portfolio/spaces" in req_keys
        assert prev["requiresSensitiveAcknowledgement"] is False
        assert len(prev["disclaimers"]) >= 2

        # Stale format version returns 409.
        stale_resp = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/preview",
            json={"formatVersion": "0.9", "datasets": ["portfolio/properties"]},
        )
        assert stale_resp.status_code == 409
        assert stale_resp.json()["code"] == "stale_format_version"

        # Oversized body (>64 KiB) returns 413 before Pydantic parsing.
        big_resp = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/preview",
            content=b" " * (65 * 1024),
            headers={"Content-Type": "application/json"},
        )
        assert big_resp.status_code == 413
        assert big_resp.json()["code"] == "request_body_too_large"

        # Unknown dataset returns 422.
        bad_ds = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/preview",
            json={"datasets": ["portfolio/not_a_real_dataset"]},
        )
        assert bad_ds.status_code == 422

        # Admission without local confirmation is rejected (403).
        req_key = "standalone-a11-key-00000001"
        no_confirm = client.post(
            EXPORTS_ROUTE_PREFIX,
            json={
                "requestKey": req_key,
                "formatVersion": "1.0",
                "datasets": ["portfolio/properties"],
                "localConfirmed": False,
            },
        )
        assert no_confirm.status_code == 403

        # Preview digest mismatch is rejected (409 preview_changed).
        mismatch = client.post(
            EXPORTS_ROUTE_PREFIX,
            json={
                "requestKey": req_key,
                "formatVersion": "1.0",
                "datasets": ["portfolio/properties"],
                "expectedSelectionDigest": "0" * 64,
                "localConfirmed": True,
            },
        )
        assert mismatch.status_code == 409
        assert mismatch.json()["code"] == "preview_changed"

        # Sensitive disclosure without explicit acknowledgement returns 422.
        no_ack = client.post(
            EXPORTS_ROUTE_PREFIX,
            json={
                "requestKey": req_key,
                "formatVersion": "1.0",
                "datasets": ["portfolio/properties"],
                "disclosures": {"includePrivateNotes": True},
                "sensitiveAcknowledged": False,
                "localConfirmed": True,
            },
        )
        assert no_ack.status_code == 422
        assert no_ack.json()["code"] == "sensitive_acknowledgement_required"

        # Valid standalone admission -> 202 Accepted, runs to complete.
        prop_prev = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/preview",
            json={"formatVersion": "1.0", "datasets": ["portfolio/properties"]},
        ).json()
        admit_resp = client.post(
            EXPORTS_ROUTE_PREFIX,
            json={
                "requestKey": req_key,
                "formatVersion": "1.0",
                "datasets": ["portfolio/properties"],
                "expectedSelectionDigest": prop_prev["selectionDigest"],
                "localConfirmed": True,
            },
        )
        assert admit_resp.status_code == 202, admit_resp.text
        admitted = admit_resp.json()
        op_id = admitted["operationId"]

        # Exact idempotent replay returns same operationId.
        replay = client.post(
            EXPORTS_ROUTE_PREFIX,
            json={
                "requestKey": req_key,
                "formatVersion": "1.0",
                "datasets": ["portfolio/properties"],
                "expectedSelectionDigest": prop_prev["selectionDigest"],
                "localConfirmed": True,
            },
        )
        assert replay.status_code == 202
        assert replay.json()["operationId"] == op_id

        # Same requestKey with different selection returns 409 request_key_conflict.
        conflict = client.post(
            EXPORTS_ROUTE_PREFIX,
            json={
                "requestKey": req_key,
                "formatVersion": "1.0",
                "datasets": ["portfolio/spaces"],
                "localConfirmed": True,
            },
        )
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "request_key_conflict"

        done = _wait_for_terminal(client, op_id)
        assert done["lifecycleState"] == "complete"
        assert done["artifactState"] == "available"
        assert done["protectedSummary"] is not None
        assert done["protectedSummary"]["isPartial"] is False

        # By-key recovery & recent list work.
        by_key = client.get(f"{EXPORTS_ROUTE_PREFIX}/by-key/{req_key}")
        assert by_key.status_code == 200
        assert by_key.json()["operationId"] == op_id

        recent = client.get(EXPORTS_ROUTE_PREFIX)
        assert recent.status_code == 200
        assert [item["operationId"] for item in recent.json()["items"]] == [op_id]

        # Reusable selection is now exposed on /catalog.
        cat2 = client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog").json()
        assert cat2["reusableSelection"] == ["portfolio/properties"]

        # Download streams a valid ZIP with strict headers and our property row.
        dl = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/{op_id}/download",
            json={"localConfirmed": True},
        )
        assert dl.status_code == 200, dl.text
        assert dl.headers["content-type"] == "application/zip"
        assert dl.headers["x-content-type-options"] == "nosniff"
        assert "no-store" in dl.headers["cache-control"]
        assert dl.headers["content-disposition"].startswith('attachment; filename="')
        with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
            names = set(zf.namelist())
            assert "README.txt" in names
            assert "export_summary.csv" in names
            assert "portfolio/properties.csv" in names
            csv_text = zf.read("portfolio/properties.csv").decode("utf-8")
            assert "Oakwood Apartments" in csv_text

        # Delete server artifact immediately invalidates subsequent downloads (410).
        deleted = client.delete(f"{EXPORTS_ROUTE_PREFIX}/{op_id}/artifact")
        assert deleted.status_code == 200
        assert deleted.json()["artifactState"] == "deleted"

        after_del = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/{op_id}/download",
            json={"localConfirmed": True},
        )
        assert after_del.status_code == 410


class _StubHostedSessions:
    """Minimal hosted session stub exercising origin/CSRF/role/step-up routing on hosted mode."""

    def __init__(self, workspace_id: str) -> None:
        self.workspace_id = workspace_id
        self.role_by_cookie = {
            "primary-tok": ("primary", "00000000-0000-4000-8000-000000000011"),
            "admin-tok": ("administrator", "00000000-0000-4000-8000-000000000012"),
            "editor-tok": ("editor", "00000000-0000-4000-8000-000000000013"),
            "reader-tok": ("reader", "00000000-0000-4000-8000-000000000014"),
        }

    def authorize_member(self, cookie: str, *, csrf: str | None = None, required_capability=None):
        entry = self.role_by_cookie.get(cookie)
        if entry is None:
            raise ExportAuthError("session_expired", 401, "Session expired.")
        role, member_id = entry
        if csrf is not None and csrf != "valid-csrf":
            raise ExportAuthError("csrf_invalid", 403, "Invalid CSRF token.")
        if required_capability == Capability.WORKSPACE_EXPORT_CSV and role != "primary":
            raise InsufficientRoleError()
        return role, member_id


class _HostedStubAuthPort:
    def __init__(self, sessions: _StubHostedSessions) -> None:
        self._sessions = sessions
        self._challenges: dict[str, ExportChallengeSpec] = {}
        self._receipts: dict[str, object] = {}

    def authenticate_primary(
        self,
        credentials: ExportRequestCredentials,
        *,
        require_csrf: bool,
        now_ms: int,
    ):
        from app.modules.exports.application.authorization import ExportAuthPrincipal
        from app.modules.exports.domain.lifecycle import ExportActorKind

        if not credentials.cookie:
            raise ExportAuthError("session_expired", 401, "Authentication required.")
        try:
            role, member_id = self._sessions.authorize_member(
                credentials.cookie,
                csrf=credentials.csrf if require_csrf else None,
                required_capability=Capability.WORKSPACE_EXPORT_CSV,
            )
        except InsufficientRoleError as exc:
            raise ExportAuthError("insufficient_role", 403, str(exc)) from exc
        return ExportAuthPrincipal(
            mode="hosted",
            workspace_id=self._sessions.workspace_id,
            workspace_generation=1,
            member_id=member_id,
            role=role,
            authority_revision=1,
            actor_kind=ExportActorKind.PRIMARY,
            session_id="sess-1",
            access_epoch=1,
            session_generation=1,
            member_session_generation=1,
        )

    def begin_challenge(
        self,
        credentials: ExportRequestCredentials,
        spec: ExportChallengeSpec,
        *,
        now_ms: int,
    ) -> ExportChallengeResult:
        cid = "chg-hosted-a11-0001"
        self._challenges[cid] = spec
        return ExportChallengeResult(
            challenge_id=cid,
            request_hash="a" * 64,
            expires_at=now_ms + 300_000,
        )

    def find_admission_receipt(self, principal, key_fp: str, *, now_ms: int):
        return self._receipts.get(key_fp)

    def verify_and_record_admission(self, principal, request, key_fp: str, *, now_ms: int):
        from app.modules.exports.application.authorization import AdmissionReceiptRecord

        if request.credentials.signed_grant != "signed-grant-token-valid-123456":
            raise ExportAuthError("verification_required", 403, "Fresh verification required.")
        rec = AdmissionReceiptRecord(
            receipt_id="rcpt-1",
            workspace_generation=principal.workspace_generation,
            member_id=principal.member_id,
            session_id=principal.session_id,
            request_key_fingerprint=key_fp,
            selection_digest=request.plan.selection_digest,
            accepted_version=request.plan.format_version,
            verified_at=now_ms,
            expires_at=now_ms + 300_000,
            revoked_at=None,
        )
        self._receipts[key_fp] = rec
        return rec

    def bind_receipt_operation(self, receipt_id: str, operation_id: str) -> None:
        return None

    def check_download_grant(self, principal, operation, credentials, *, now_ms: int):
        return "grant-1", now_ms + 300_000

    def verify_download_step_up(self, principal, operation, credentials, *, now_ms: int):
        return "grant-2", now_ms + 300_000


def test_hosted_router_enforces_origin_csrf_roles_and_step_up(tmp_path: Path) -> None:
    _cfg_path, db_path = _init_standalone_workspace(tmp_path)
    _seed_property(db_path)

    eng = create_engine(f"sqlite:///{db_path}")
    with eng.connect() as conn:
        ws_id = str(
            conn.execute(
                text("SELECT workspace_id FROM workspace_metadata WHERE singleton = 1")
            ).scalar_one()
        )
    eng.dispose()

    sessions = _StubHostedSessions(ws_id)
    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=db_path,
            exports_root=tmp_path / "hosted-exports",
            runtime=type("Rt", (), {"ready": True, "can_write": True, "degraded_modules": {}})(),
            workspace_display_name_reader=lambda: "Hosted Workspace",
        )
    )
    svc = rt.get_service()
    # Swap in hosted mode config & hosted auth stub to test hosted HTTP boundary directly.
    svc._auth = ExportAuthorizationService(_HostedStubAuthPort(sessions), svc._store)  # noqa: SLF001
    svc._config = type(svc._config)(  # noqa: SLF001
        mode="hosted",
        reauth_path_builder=lambda cid: (
            f"/auth/start?recent_challenge={cid}&return_to=%2Fsettings%2Fdata%2Fexport"
        ),
    )

    origin = "https://alpha.example.test"
    hosted_app = FastAPI()
    hosted_app.include_router(build_exports_router(lambda: svc, mode="hosted", origin=origin))
    try:
        with TestClient(hosted_app, base_url=origin) as client:
            # Missing session cookie -> 401.
            assert client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog").status_code == 401

            cookie_name = IdentityCookiePolicy().operator
            # Administrator, Editor, and Reader are denied (403).
            for bad_cookie in ("admin-tok", "editor-tok", "reader-tok"):
                r = client.get(
                    f"{EXPORTS_ROUTE_PREFIX}/catalog",
                    headers={"Cookie": f"{cookie_name}={bad_cookie}"},
                )
                assert r.status_code == 403
                assert r.json()["code"] == "insufficient_role"

            # Cross-origin mutation rejected with 403 before JSON parsing.
            bad_origin = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/preview",
                headers={
                    "Origin": "https://evil.example.test",
                    "Cookie": f"{cookie_name}=primary-tok",
                    "X-EPM-CSRF": "valid-csrf",
                },
                json={"datasets": ["portfolio/properties"]},
            )
            assert bad_origin.status_code == 403
            assert bad_origin.json()["code"] == "origin_denied"

            # Primary with valid origin/cookie/CSRF succeeds on catalog, preview & challenge.
            auth_headers = {
                "Origin": origin,
                "Cookie": f"{cookie_name}=primary-tok",
                "X-EPM-CSRF": "valid-csrf",
            }
            cat = client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog", headers=auth_headers)
            assert cat.status_code == 200
            assert cat.json()["accessMode"] == "hosted"

            ch = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/challenges/generate",
                headers=auth_headers,
                json={
                    "requestKey": "hosted-a11-key-00000001",
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                },
            )
            assert ch.status_code == 200, ch.text
            ch_body = ch.json()
            assert ch_body["challengeId"] == "chg-hosted-a11-0001"
            assert "/auth/start?recent_challenge=chg-hosted-a11-0001" in ch_body["reauthUrl"]

            # Admit without step-up grant -> 403 verification_required.
            no_grant = client.post(
                EXPORTS_ROUTE_PREFIX,
                headers=auth_headers,
                json={
                    "requestKey": "hosted-a11-key-00000001",
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                },
            )
            assert no_grant.status_code == 403
            assert no_grant.json()["code"] == "verification_required"

            # Admit with valid signed step-up grant -> 202 Accepted.
            ok = client.post(
                EXPORTS_ROUTE_PREFIX,
                headers=auth_headers,
                json={
                    "requestKey": "hosted-a11-key-00000001",
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                    "recentAuthGrant": "signed-grant-token-valid-123456",
                },
            )
            assert ok.status_code == 202, ok.text
    finally:
        rt.shutdown()
        assert HostedExportAuthAdapter is not None
