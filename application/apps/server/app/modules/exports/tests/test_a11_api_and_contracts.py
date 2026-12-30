"""Slice A11 tests: DATA-004 HTTP API (standalone & real hosted destination), auth-first, reconciliation, dynamic README & OpenAPI."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import socket
import tempfile
import time
import zipfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.bootstrap.api import create_app
from app.modules.exports.api.router import EXPORTS_ROUTE_PREFIX
from app.modules.exports.application.authorization import ExportRequestCredentials
from app.modules.exports.application.service import AdmitExportInput
from app.modules.exports.application.store_ports import AdmitOperationRequest
from app.modules.exports.domain.lifecycle import ExportActorKind, ExportJobState
from app.modules.exports.domain.models import DisclosureOptions
from app.modules.exports.infrastructure.host_capacity import (
    FileHostCapacityManager,
    HostCapacityConfig,
)
from app.modules.exports.infrastructure.runtime_factory import (
    ExportsRuntimeConfig,
    LazyWorkspaceExportsRuntime,
    build_release_a_registry,
)
from app.modules.exports.infrastructure.store import ExportsStore
from app.modules.exports.tests.test_a3_authorization import _HostedFixture
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
    compose_operator_identity,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import application_root

CENTRAL_ORIGIN = "https://login.epmdemo.xyz"
COOKIE_NAME = IdentityCookiePolicy().operator


def _init_standalone_workspace(tmp_path: Path, *, assigned_id=None) -> tuple[Path, Path, str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    ws_dir = tmp_path / "workspace"
    cfg_path = tmp_path / "local-config.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_dir)}), encoding="utf-8")
    svc = WorkspaceService.from_local_config(cfg_path)
    manifest = svc.initialize(assigned_id=assigned_id)
    return cfg_path, svc.paths.database, manifest.workspace_id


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


def _wait_for_terminal(
    client: TestClient,
    op_id: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_s: float = 10.0,
) -> dict:
    deadline = time.monotonic() + timeout_s
    last: dict = {}
    while time.monotonic() < deadline:
        resp = client.get(f"{EXPORTS_ROUTE_PREFIX}/{op_id}", headers=headers)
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
    cfg_path, db_path, _ws_id = _init_standalone_workspace(tmp_path)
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
        assert cat["coverageScope"] == "full_records"
        assert cat["accessMode"] == "standalone"
        assert cat["outstandingMilestoneBCategories"] == []
        assert cat["reusableSelection"] is None
        avail_cats = [c["key"] for c in cat["categories"] if c["available"]]
        assert avail_cats == [
            "portfolio",
            "people",
            "leases",
            "money",
            "maintenance",
            "inspections",
            "tasks",
            "communications",
            "owners",
            "reviews",
            "documents",
        ]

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

        # Provider opt-in works individually when provider_references is selected with flag ON.
        prov_prev = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/preview",
            json={
                "formatVersion": "1.0",
                "datasets": ["people/providers", "people/provider_references"],
                "disclosures": {"includeProviderReferences": True},
            },
        )
        assert prov_prev.status_code == 200, prov_prev.text
        assert prov_prev.json()["requiresSensitiveAcknowledgement"] is True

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


def test_startup_reconciliation_runs_before_reads_and_cleans_orphans(tmp_path: Path) -> None:
    """A11-04 regression: reads after restart observe reconciled abandoned jobs & orphan cleanup."""
    _cfg_path, db_path, ws_id = _init_standalone_workspace(tmp_path)
    _seed_property(db_path)
    exports_root = tmp_path / "exports-reconcile"
    exports_root.mkdir(mode=0o700)
    spool_dir = exports_root / "spool"
    spool_dir.mkdir(mode=0o700)

    now_ms = int(time.time() * 1000)
    store = ExportsStore(exports_root / "exports.sqlite", application_directory=application_root())
    store.ensure_binding(ws_id, now_ms=now_ms)
    reg, _ = build_release_a_registry()
    plan = reg.plan_selection(["portfolio/properties"], disclosures=DisclosureOptions())
    admitted = store.admit_operation(
        AdmitOperationRequest(
            workspace_id=ws_id,
            workspace_generation=1,
            initiating_member_id="00000000-0000-4000-8000-000000000001",
            authority_revision=1,
            raw_request_key="abandoned-job-key-00001",
            plan=plan,
            reserved_bytes=4 * 1024 * 1024,
            actor_kind=ExportActorKind.STANDALONE_OWNER,
        ),
        now_ms=now_ms,
    )
    store.mark_started(
        ws_id,
        admitted.operation.operation_id,
        snapshot_at_utc="2026-01-01T00:00:00Z",
        now_ms=now_ms + 10,
    )
    cap = FileHostCapacityManager(HostCapacityConfig(spool_dir=spool_dir))
    cap.reserve_bytes(admitted.operation.operation_id, 4 * 1024 * 1024)
    artifacts_dir = spool_dir / "artifacts"
    artifacts_dir.mkdir(mode=0o700)
    orphan_file = artifacts_dir / "art-00000000000000000000000000000001.enc"
    orphan_file.write_bytes(b"orphaned-ciphertext")
    store.close()

    # Simulate process restart: first call is read-only list_recent (NO new admission).
    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=db_path,
            exports_root=exports_root,
            runtime=type("Rt", (), {"ready": True, "can_write": True, "degraded_modules": {}})(),
            workspace_display_name_reader=lambda: "Restarted Portfolio",
        )
    )
    try:
        svc = rt.get_service()
        recent = svc.list_recent(ExportRequestCredentials())
        assert len(recent) == 1
        assert recent[0].operation_id == admitted.operation.operation_id
        assert recent[0].lifecycle_state == ExportJobState.INTERRUPTED
        assert not orphan_file.exists()
        assert admitted.operation.operation_id not in cap.list_reservation_operation_ids()
    finally:
        rt.shutdown()


def test_package_executor_reads_live_read_only_and_display_name_state(tmp_path: Path) -> None:
    """A11-05 regression: README reflects runtime state at execution time, not lazy init time."""
    _cfg_path, db_path, _ws_id = _init_standalone_workspace(tmp_path)
    _seed_property(db_path)

    class _DynamicRuntime:
        ready = True
        can_write = True
        degraded_modules: dict = {}

    dyn_rt = _DynamicRuntime()
    name_box = ["Initial Portfolio Name"]
    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=db_path,
            exports_root=tmp_path / "exports-dynamic",
            runtime=dyn_rt,
            workspace_display_name_reader=lambda: name_box[0],
        )
    )
    try:
        svc = rt.get_service()
        # Mutate runtime AFTER lazy initialization!
        dyn_rt.can_write = False
        name_box[0] = "Updated Read-Only Portfolio"

        op = svc.admit_export(
            AdmitExportInput(
                raw_request_key="dynamic-readme-key-00001",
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
        stream = svc.prepare_download(
            op.operation_id, ExportRequestCredentials(local_confirmed=True)
        )
        zip_bytes = b"".join(stream.chunks)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            readme = zf.read("README.txt").decode("utf-8")
        assert "Updated Read-Only Portfolio" in readme
        assert "read-only" in readme.lower()
    finally:
        rt.shutdown()


class _CentralStub:
    def request_unit_refresh(self) -> None:
        return None


def _build_hosted_test_app(
    tmp_path: Path,
    *,
    recovery_mode: bool = False,
) -> tuple[FastAPI, _HostedFixture, socket.socket, Path, object]:
    fixture = _HostedFixture(tmp_path)
    _cfg, db_path, _ws_id = _init_standalone_workspace(tmp_path / "biz", assigned_id=fixture.ws_id)
    _seed_property(db_path)

    sock_dir = Path(tempfile.mkdtemp(prefix="epm-a11-", dir="/tmp"))
    sock_path = sock_dir / "id.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_path))

    class _FakeRuntime:
        ready = True
        can_write = True
        workspace_id = fixture.ws_id
        degraded_modules: dict = {}

        def is_module_degraded(self, _m: str) -> bool:
            return False

    fake_runtime = _FakeRuntime()
    app = FastAPI()
    app.state.workspace_runtime = fake_runtime
    inputs = OperatorIdentityInputs(
        engine=fixture.access_engine,
        binding=lambda: fixture.binding,
        signer=IdentitySigner("dest-k1", Ed25519PrivateKey.generate()),
        central_key=lambda _b, _svc, kid: (
            fixture.signer.key.public_key() if kid == fixture.signer.key_id else None
        ),
        central=_CentralStub(),  # type: ignore[arg-type]
        clock=lambda: fixture.now[0],
        listener=listener,
        relay_uid=os.getuid(),
        source_origin=fixture.binding.target_origin,
        central_origin=CENTRAL_ORIGIN,
        recovery_mode=recovery_mode,
    )
    serve_identity = compose_operator_identity(app, fake_runtime, inputs, database=db_path)
    return app, fixture, listener, sock_dir, serve_identity


def test_real_hosted_destination_wiring_auth_first_step_up_and_shutdown(tmp_path: Path) -> None:
    """A11-03 & A11-07: Real operator_identity_runtime + DestinationHTTP + HostedExportAuthAdapter."""
    app, fixture, listener, sock_dir, _serve = _build_hosted_test_app(tmp_path, recovery_mode=False)
    origin = fixture.binding.target_origin
    admin_mid = fixture.seed_member("administrator", "sub-admin", "admin@example.test", "Admin")
    editor_mid = fixture.seed_member("editor", "sub-editor", "editor@example.test", "Editor")
    reader_mid = fixture.seed_member("reader", "sub-reader", "reader@example.test", "Reader")
    primary_sid, primary_tok, primary_csrf = fixture.seed_session(
        fixture.primary_member_id, "sub-primary"
    )
    _, admin_tok, admin_csrf = fixture.seed_session(admin_mid, "sub-admin")
    _, editor_tok, editor_csrf = fixture.seed_session(editor_mid, "sub-editor")
    _, reader_tok, reader_csrf = fixture.seed_session(reader_mid, "sub-reader")

    try:
        with TestClient(app, base_url=origin) as client:
            exports_rt = app.state.hosted_exports_runtime
            assert exports_rt is not None

            # A11-03: Unauthenticated caller with stale formatVersion gets 401 (never 409) & worker stays stopped.
            unauth_ch = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/challenges/generate",
                headers={"Origin": origin},
                json={
                    "requestKey": "unauth-probe-key-000001",
                    "formatVersion": "0.9",
                    "datasets": ["portfolio/properties"],
                },
            )
            assert unauth_ch.status_code == 401
            unauth_admit = client.post(
                EXPORTS_ROUTE_PREFIX,
                headers={"Origin": origin},
                json={
                    "requestKey": "unauth-probe-key-000001",
                    "formatVersion": "0.9",
                    "datasets": ["portfolio/properties"],
                    "expectedSelectionDigest": "0" * 64,
                },
            )
            assert unauth_admit.status_code == 401
            assert exports_rt.get_service()._started is False  # noqa: SLF001

            # A11-03 & A11-07: Non-Primary roles get 403 even with stale version / unacked sensitive flags.
            for tok, csrf in (
                (admin_tok, admin_csrf),
                (editor_tok, editor_csrf),
                (reader_tok, reader_csrf),
            ):
                role_headers = {
                    "Origin": origin,
                    "Cookie": f"{COOKIE_NAME}={tok}",
                    "X-EPM-CSRF": csrf,
                }
                assert (
                    client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog", headers=role_headers).status_code
                    == 403
                )
                r_ch = client.post(
                    f"{EXPORTS_ROUTE_PREFIX}/challenges/generate",
                    headers=role_headers,
                    json={
                        "requestKey": "non-primary-probe-00001",
                        "formatVersion": "0.9",
                        "datasets": ["portfolio/properties"],
                        "disclosures": {"includePrivateNotes": True},
                        "sensitiveAcknowledged": False,
                    },
                )
                assert r_ch.status_code == 403
                r_admit = client.post(
                    EXPORTS_ROUTE_PREFIX,
                    headers=role_headers,
                    json={
                        "requestKey": "non-primary-probe-00001",
                        "formatVersion": "0.9",
                        "datasets": ["portfolio/properties"],
                        "expectedSelectionDigest": "0" * 64,
                    },
                )
                assert r_admit.status_code == 403
            assert exports_rt.get_service()._started is False  # noqa: SLF001

            # Wrong origin & missing CSRF -> 403.
            bad_origin = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/preview",
                headers={
                    "Origin": "https://evil.example.test",
                    "Cookie": f"{COOKIE_NAME}={primary_tok}",
                    "X-EPM-CSRF": primary_csrf,
                },
                json={"datasets": ["portfolio/properties"]},
            )
            assert bad_origin.status_code == 403
            missing_csrf = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/preview",
                headers={"Origin": origin, "Cookie": f"{COOKIE_NAME}={primary_tok}"},
                json={"datasets": ["portfolio/properties"]},
            )
            assert missing_csrf.status_code == 403

            # Primary succeeds end-to-end with real DestinationIdentity + HostedExportAuthAdapter.
            primary_headers = {
                "Origin": origin,
                "Cookie": f"{COOKIE_NAME}={primary_tok}",
                "X-EPM-CSRF": primary_csrf,
            }
            cat = client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog", headers=primary_headers)
            assert cat.status_code == 200, cat.text
            assert cat.json()["accessMode"] == "hosted"

            prev = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/preview",
                headers=primary_headers,
                json={"formatVersion": "1.0", "datasets": ["portfolio/properties"]},
            )
            assert prev.status_code == 200, prev.text
            digest = prev.json()["selectionDigest"]

            req_key = "real-hosted-a11-key-0001"
            ch = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/challenges/generate",
                headers=primary_headers,
                json={
                    "requestKey": req_key,
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                },
            )
            assert ch.status_code == 200, ch.text
            ch_body = ch.json()
            assert "/auth/start?recent_challenge=" in ch_body["reauthUrl"]

            # Admit without grant -> 403 verification_required.
            no_grant = client.post(
                EXPORTS_ROUTE_PREFIX,
                headers=primary_headers,
                json={
                    "requestKey": req_key,
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                    "expectedSelectionDigest": digest,
                },
            )
            assert no_grant.status_code == 403

            # Sign a real Ed25519 RecentAuthGrant for this exact challenge & session.
            signed_grant = fixture.sign_recent_grant(
                challenge_id=ch_body["challengeId"],
                session_id=primary_sid,
                request_hash=ch_body["requestHash"],
            )
            admit = client.post(
                EXPORTS_ROUTE_PREFIX,
                headers=primary_headers,
                json={
                    "requestKey": req_key,
                    "formatVersion": "1.0",
                    "datasets": ["portfolio/properties"],
                    "expectedSelectionDigest": digest,
                    "recentAuthGrant": signed_grant.get_secret_value(),
                },
            )
            assert admit.status_code == 202, admit.text
            op_id = admit.json()["operationId"]

            done = _wait_for_terminal(client, op_id, headers=primary_headers)
            assert done["lifecycleState"] == "complete"
            assert done["artifactState"] == "available"

            dl = client.post(
                f"{EXPORTS_ROUTE_PREFIX}/{op_id}/download",
                headers=primary_headers,
                json={},
            )
            assert dl.status_code == 200, dl.text
            assert dl.headers["content-type"] == "application/zip"
            assert "no-store" in dl.headers["cache-control"]
            with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
                assert "Oakwood Apartments" in zf.read("portfolio/properties.csv").decode("utf-8")

            # Explicit shutdown cleans up worker & store handles cleanly.
            exports_rt.shutdown()
            assert exports_rt._service is None  # noqa: SLF001
    finally:
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        fixture.close()


def test_hosted_recovery_mode_returns_503_with_security_headers(tmp_path: Path) -> None:
    """A11-06 regression: recovery_mode returns 503 recovery_mode_active with security headers."""
    app, fixture, listener, sock_dir, _serve = _build_hosted_test_app(tmp_path, recovery_mode=True)
    origin = fixture.binding.target_origin
    try:
        with TestClient(app, base_url=origin) as client:
            resp = client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog")
            assert resp.status_code == 503
            assert resp.json()["code"] == "recovery_mode_active"
            assert resp.headers["x-content-type-options"] == "nosniff"
            assert "no-store" in resp.headers["cache-control"]
    finally:
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        fixture.close()
