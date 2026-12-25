"""Focused backend tests for STORAGE-001.5 review findings (#1, #2, #3, #6)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import date
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.bootstrap.api import create_app
from app.modules.files.infrastructure.cse_crypto import CseContext
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.r2_content_store import R2ProxyContentStore
from app.modules.inspections.application.service import AreaInput, ObservationInput
from app.modules.inspections.tests.commands import inspection_command
from app.modules.leases.application.service import (
    LeaseCreateCommand,
    ParticipantCommand,
    TermCommand,
    TerminationCaseCommand,
)
from app.modules.leases.tests.commands import lease_command
from app.modules.owner_management.application.service import ConcernCreateCommand
from app.modules.portfolio.application.service import (
    OwnershipInput,
    PartyCreateCommand,
    PropertyCreateCommand,
)
from app.modules.portfolio.tests.commands import create_party, inventory_command
from app.modules.tenants.application.service import TenantCreateCommand
from app.platform.testing_client import LocalApiClient
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobAlreadyExists,
    BlobNotFound,
    BlobObjectMetadata,
)
from app.modules.host_agent.infrastructure.blob_reservations import LeaseRecord
from app.modules.host_agent.infrastructure.blob_transport import ByteRange
from app.modules.hosted_access.api.operator_settings import (
    OperatorSettingsInputs,
    operator_settings_router,
)
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    _build_evidence_verifier,
    _read_evidence_integrity,
    _source_guards,
)
from app.modules.hosted_access.infrastructure.usage_accounting import measure_logical_usage
from app.modules.hosted_admin.application.pilot_contracts import (
    AdminCommand,
    RefreshSource,
)
from app.modules.hosted_admin.infrastructure.admin_control import (
    AdminControlService,
    SourceObservationReading,
)
from app.modules.hosted_admin.infrastructure.policy_bootstrap import bootstrap_pilot_v1_policy
from app.modules.hosted_admin.infrastructure.schema_store import DeploymentMetadata, bind_deployment
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig, application_root
from app.platform.hosted_contracts.authority import AdminAuthority, ObservationQuery
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import DeploymentScope, WorkspaceScope
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


class _FakeBlobProxy:
    """In-memory R2 blob proxy tracking range reads for Finding #3 verification."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.leases: dict[str, str] = {}
        self.range_calls: list[tuple[str, tuple[int, int] | None]] = []

    def head_blob(self, content_sha256: str) -> BlobObjectMetadata:
        data = self.blobs.get(content_sha256)
        if data is None:
            return BlobObjectMetadata(exists=False, key=content_sha256)
        return BlobObjectMetadata(
            exists=True,
            key=content_sha256,
            size=len(data),
            etag=f"etag-{content_sha256[:8]}",
        )

    def acquire_lease(
        self, content_sha256: str, *, owner_container_instance_id: str, ttl_seconds: int = 300
    ) -> LeaseRecord:
        lid = str(uuid4())
        self.leases[lid] = "active"
        return LeaseRecord(
            lease_id=lid,
            deployment_id="dep-test",
            operator_id="op-test",
            content_sha256=content_sha256,
            state="active",
            owner_container_instance_id=owner_container_instance_id,
            expires_at_ms=9_999_999_999,
        )

    def put_blob(self, content_sha256: str, *, content_length: int, chunks) -> BlobObjectMetadata:
        raw = b"".join(chunks)
        assert len(raw) == content_length
        if content_sha256 in self.blobs:
            raise BlobAlreadyExists("Already exists.")
        self.blobs[content_sha256] = raw
        return BlobObjectMetadata(
            exists=True,
            key=content_sha256,
            size=len(raw),
            etag=f"etag-{content_sha256[:8]}",
        )

    def confirm_lease_for_commit(self, lease_id: str, content_sha256: str) -> LeaseRecord:
        self.leases[lease_id] = "committing"
        return LeaseRecord(
            lease_id=lease_id,
            deployment_id="dep-test",
            operator_id="op-test",
            content_sha256=content_sha256,
            state="committing",
            owner_container_instance_id="ctr-1",
            expires_at_ms=9_999_999_999,
        )

    def release_lease(self, lease_id: str) -> bool:
        return self.leases.pop(lease_id, None) is not None

    def get_blob_stream(self, content_sha256: str, *, byte_range: ByteRange | None = None):
        data = self.blobs.get(content_sha256)
        if data is None:
            raise BlobNotFound("missing")
        if byte_range is not None:
            self.range_calls.append((content_sha256, (byte_range.start, byte_range.end)))
            sliced = data[byte_range.start : byte_range.end + 1]
            meta = BlobObjectMetadata(
                exists=True,
                key=content_sha256,
                size=len(sliced),
                etag=f"etag-{content_sha256[:8]}",
            )
            return meta, iter((sliced,))
        self.range_calls.append((content_sha256, None))
        meta = BlobObjectMetadata(
            exists=True,
            key=content_sha256,
            size=len(data),
            etag=f"etag-{content_sha256[:8]}",
        )
        return meta, iter((data,))


def _minimal_png() -> bytes:
    # Minimal valid PNG header + IEND for upload verifier magic checks.
    return (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


class _FakeKmsProxy:
    def kms_wrap(self, key_ref: str, plaintext_kek: bytes, *, aad: bytes) -> bytes:
        return key_ref.encode("ascii") + b"|" + aad + b"|" + plaintext_kek

    def kms_unwrap(self, key_ref: str, wrapped_kek: bytes, *, aad: bytes) -> bytes:
        prefix = key_ref.encode("ascii") + b"|" + aad + b"|"
        assert wrapped_kek.startswith(prefix)
        return wrapped_kek[len(prefix) :]


def _setup_workspace_app(tmp_path: Path, *, use_r2: bool = False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    os.chmod(tmp_path, 0o700)
    ws_dir = tmp_path / "workspace"
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_dir)}), encoding="utf-8")
    cfg = LocalConfig(workspace_path=ws_dir, config_path=cfg_path)
    WorkspaceService(cfg).initialize()
    app = create_app(cfg_path)
    proxy = None
    if use_r2:
        proxy = _FakeBlobProxy()
        rec_db = tmp_path / "recovery.sqlite"
        initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())
        key_store = EvidenceKeyStore(
            rec_db,
            kms_proxy=_FakeKmsProxy(),
            kms_key_ref="kms-test-key",
        )
        key_store.ensure_active_key()
        dep_uuid = str(uuid4())
        op_uuid = str(uuid4())
        ws_uuid = str(uuid4())
        r2_store = R2ProxyContentStore(
            blob_proxy=proxy,
            key_store=key_store,
            context=CseContext(
                deployment_id=dep_uuid,
                operator_id=op_uuid,
                workspace_id=ws_uuid,
            ),
            owner_container_instance_id="ctr-1",
        )
        file_service = app.state.file_service
        file_service.content_store = r2_store
        file_service.content_stores["r2"] = r2_store
        app.state.file_verification_service.stores["r2"] = r2_store
    return app, ws_dir / "database" / "property-management.sqlite", proxy


def _seed_observation_and_concern(app):
    owner = create_party(
        app.state.portfolio_service, PartyCreateCommand("individual", "Alex Owner")
    )
    prop = inventory_command(
        app.state.portfolio_service,
        "create_property",
        PropertyCreateCommand(
            "Oak House",
            "10 Oak St",
            "Austin",
            "US",
            "single_family_home",
            (OwnershipInput("client_owner", owner.id),),
            region="TX",
            postal_code="78701",
        ),
    )
    space_id = app.state.portfolio_service.get_property(prop.id)["spaces"][0]["id"]
    tenant = app.state.tenant_service.create(
        TenantCreateCommand(
            "individual",
            "Taylor Tenant",
            official_ids=(
                {"document_type": "passport", "issuing_country": "US", "last_four": "TEST"},
            ),
        ),
        expected_revision=0,
        idempotency_key=str(uuid4()),
    )
    today = date(2026, 12, 1)
    draft = lease_command(
        app.state.lease_service,
        "create",
        LeaseCreateCommand(
            space_id,
            "residential",
            today,
            date(2026, 12, 31),
            today,
            TermCommand(150_000, "USD", "monthly", 1, 0),
            (ParticipantCommand(tenant["id"], "primary_tenant"),),
        ),
    )
    lease = lease_command(
        app.state.lease_service,
        "execute",
        draft["id"],
        executed_on=today,
        confirmed=True,
        expected_revision=app.state.portfolio_service.get_space_status(space_id)["revision"],
        idempotency_key=str(uuid4()),
    )
    report = inspection_command(
        app.state.inspection_service,
        "create",
        lease["id"],
        report_kind="pre_move_in",
        walkthrough_on=date(2026, 12, 1),
        conducted_by="Operator",
        areas=(
            AreaInput(
                "Kitchen",
                (ObservationInput("Floor", "good", notes="Clean"),),
            ),
        ),
    )
    concern = app.state.owner_concern_service.create(
        ConcernCreateCommand(
            owner_party_id=owner.id,
            property_id=prop.id,
            concern_type="general_rental",
            summary="Roof leak check",
            description="Inspect attic.",
            raised_at_utc=None,
            priority="normal",
            idempotency_key=str(uuid4()),
        ),
        expected_revision=0,
    )
    obs_id = report["areas"][0]["observations"][0]["id"]
    return prop.id, report["id"], lease["id"], obs_id, concern["id"]


def test_finding_1_inspection_evidence_post_replay_and_reload_local_and_r2(tmp_path):
    """Finding #1: Inspection evidence POST, replay, and report reload work for local and R2."""
    for provider in ("local", "r2"):
        app, _, _ = _setup_workspace_app(tmp_path / provider, use_r2=(provider == "r2"))
        with LocalApiClient(app) as client:
            _, report_id, _, obs_id, _ = _seed_observation_and_concern(app)
            idem = str(uuid4())
            png = _minimal_png()

            first = client.post(
                f"/api/condition-observations/{obs_id}/evidence",
                data={
                    "purpose": "condition_photo",
                    "expected_revision": "1",
                    "idempotency_key": idem,
                },
                files={"file": ("photo.png", png, "image/png")},
            )
            assert first.status_code == 201, first.text
            body = first.json()
            assert body["storageProvider"] == provider
            assert body["integrityCheckState"] == "verified"

            replay = client.post(
                f"/api/condition-observations/{obs_id}/evidence",
                data={
                    "purpose": "condition_photo",
                    "expected_revision": "1",
                    "idempotency_key": idem,
                },
                files={"file": ("photo.png", png, "image/png")},
            )
            assert replay.status_code == 201, replay.text
            assert replay.json()["id"] == body["id"]
            assert replay.json()["storageProvider"] == provider
            assert replay.json()["integrityCheckState"] == "verified"

            reloaded = client.get(f"/api/condition-reports/{report_id}")
            assert reloaded.status_code == 200, reloaded.text
            files = reloaded.json()["areas"][0]["observations"][0]["files"]
            assert len(files) == 1
            assert files[0]["storageProvider"] == provider
            assert files[0]["integrityCheckState"] == "verified"


def test_finding_2_restored_verification_pending_in_settings_and_evidence_views(tmp_path):
    """Finding #2: Settings exposes real counts + resumable retry; views emit integrityCheckState."""
    app, db_path, _ = _setup_workspace_app(tmp_path, use_r2=True)
    with LocalApiClient(app) as client:
        _, report_id, _, obs_id, concern_id = _seed_observation_and_concern(app)
        png = _minimal_png()

        obs_upload = client.post(
            f"/api/condition-observations/{obs_id}/evidence",
            data={
                "purpose": "condition_photo",
                "expected_revision": "1",
                "idempotency_key": str(uuid4()),
            },
            files={"file": ("restored-photo.png", png, "image/png")},
        )
        assert obs_upload.status_code == 201, obs_upload.text
        obs_file_id = obs_upload.json()["id"]

        concern_upload = client.post(
            "/api/files",
            data={
                "entity_type": "owner_concern",
                "entity_id": concern_id,
                "purpose": "supporting_document",
                "idempotency_key": str(uuid4()),
            },
            files={"file": ("restored-concern.png", png, "image/png")},
        )
        assert concern_upload.status_code == 201, concern_upload.text
        concern_file_id = concern_upload.json()["id"]

        # Simulate post-restore reconciliation marking both available files verification_pending.
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "UPDATE file_content_locations SET integrity_check_state = 'verification_pending' "
                "WHERE file_id IN (?, ?)",
                (obs_file_id, concern_file_id),
            )
            conn.commit()

        # Both inspection report and concern file list must propagate verification_pending.
        report_files = client.get(f"/api/condition-reports/{report_id}").json()["areas"][0][
            "observations"
        ][0]["files"]
        assert report_files[0]["storageState"] == "available"
        assert report_files[0]["integrityCheckState"] == "verification_pending"

        concern_files = client.get(f"/api/files/owner-concerns/{concern_id}").json()
        assert concern_files[0]["storageState"] == "available"
        assert concern_files[0]["integrityCheckState"] == "verification_pending"

        # Wire Settings router with the real _source_guards RLock, _read_evidence_integrity,
        # and _build_evidence_verifier (Finding #2 production lock guard).
        from types import SimpleNamespace

        _, real_lock, _ = _source_guards(
            SimpleNamespace(ready=True, can_write=True, workspace_id="ws-test"),
            SimpleNamespace(engine=None, binding=lambda: None),
            "https://demo-a.stedana.com",
        )

        class _DummySessions:
            class _Dest:
                def binding(self):
                    return SimpleNamespace(
                        scope=WorkspaceScope(
                            operator_id=str(uuid4()),
                            workspace_id=str(uuid4()),
                        )
                    )

            destination = _Dest()

            def authorize_read_with_refresh(self, _cookie, _central):
                return None

            def authorize_with_restore(self, _cookie, *, csrf=None, write=False):
                assert write and csrf == "csrf-ok"

        settings_app = FastAPI()
        settings_app.include_router(
            operator_settings_router(
                _DummySessions(),
                OperatorSettingsInputs(
                    origin="https://demo-a.stedana.com",
                    usage_reader=lambda: None,
                    support_contact="support@stedana.com",
                    evidence_integrity_reader=lambda: _read_evidence_integrity(db_path),
                    evidence_verifier=_build_evidence_verifier(app, db_path, real_lock),
                ),
                central=object(),
            )
        )
        cookie_name = IdentityCookiePolicy().operator
        with TestClient(settings_app, base_url="https://demo-a.stedana.com") as settings_client:
            before = settings_client.get(
                "/api/hosted/settings",
                headers={"cookie": f"{cookie_name}=sess-1"},
            )
            assert before.status_code == 200, before.text
            integrity_before = before.json()["evidenceIntegrity"]
            assert integrity_before["verificationPendingCount"] == 2
            assert integrity_before["verifiedCount"] == 0
            assert integrity_before["canRetryVerification"] is True

            verified = settings_client.post(
                "/api/hosted/settings/verify-evidence",
                headers={
                    "cookie": f"{cookie_name}=sess-1",
                    "origin": "https://demo-a.stedana.com",
                    "x-epm-csrf": "csrf-ok",
                },
            )
            assert verified.status_code == 200, verified.text
            vbody = verified.json()
            assert vbody["complete"] is True
            assert vbody["verifiedInRunCount"] == 2
            assert vbody["evidenceIntegrity"]["verificationPendingCount"] == 0
            assert vbody["evidenceIntegrity"]["verifiedCount"] == 2

        # Views now reflect verified.
        assert (
            client.get(f"/api/files/owner-concerns/{concern_id}").json()[0]["integrityCheckState"]
            == "verified"
        )


def test_finding_3_r2_cross_chunk_range_streaming_without_full_download(tmp_path):
    """Finding #3: R2 HTTP Range requests stream via read_range with bounded upstream reads."""
    app, _, proxy = _setup_workspace_app(tmp_path, use_r2=True)
    assert proxy is not None
    with LocalApiClient(app) as client:
        _, _, _, _, concern_id = _seed_observation_and_concern(app)
        chunk_bytes = 256 * 1024
        # Build a >2-chunk (300 KiB) plain text file crossing the 256 KiB CSE chunk boundary.
        plaintext = b"0123456789abcdef" * ((chunk_bytes + 40_000) // 16)
        uploaded = client.post(
            "/api/files",
            data={
                "entity_type": "owner_concern",
                "entity_id": concern_id,
                "purpose": "supporting_document",
                "idempotency_key": str(uuid4()),
            },
            files={"file": ("notes.txt", plaintext, "text/plain")},
        )
        assert uploaded.status_code == 201, uploaded.text
        file_id = uploaded.json()["id"]
        sha = hashlib.sha256(plaintext).hexdigest()
        total_ciphertext_bytes = len(proxy.blobs[sha])

        # Fail immediately if download_snapshot is ever invoked on a Range request.
        r2_store = app.state.file_service.content_stores["r2"]
        r2_store.download_snapshot = lambda _item: (_ for _ in ()).throw(  # type: ignore[method-assign]
            AssertionError("download_snapshot must not be called for Range requests")
        )
        proxy.range_calls.clear()

        start = chunk_bytes - 1024
        end = chunk_bytes + 2047
        resp = client.get(
            f"/api/files/{file_id}/content",
            headers={"Range": f"bytes={start}-{end}"},
        )
        assert resp.status_code == 206, resp.text
        assert resp.headers["content-range"] == f"bytes {start}-{end}/{len(plaintext)}"
        assert resp.headers["accept-ranges"] == "bytes"
        assert resp.headers["cache-control"] == "no-store"
        assert resp.content == plaintext[start : end + 1]
        assert len(proxy.range_calls) >= 1
        # Every upstream call must be a bounded byte range (never None / full object).
        assert all(rng is not None for _, rng in proxy.range_calls)
        fetched_ciphertext = sum(rng[1] - rng[0] + 1 for _, rng in proxy.range_calls if rng)
        assert fetched_ciphertext <= total_ciphertext_bytes

        # Unsatisfiable range returns 416.
        bad = client.get(
            f"/api/files/{file_id}/content",
            headers={"Range": f"bytes={len(plaintext) + 100}-{len(plaintext) + 200}"},
        )
        assert bad.status_code == 416
        assert bad.headers["content-range"] == f"bytes */{len(plaintext)}"


def test_finding_6_admin_separates_sqlite_and_r2_measurements(tmp_path):
    """Finding #6: Admin list & detail project SQLite bytes, R2 dedup bytes, and R2 object count."""
    # 1. Build a real business workspace with BOTH a local attachment and an R2 attachment.
    app, db_path, _ = _setup_workspace_app(tmp_path / "op", use_r2=False)
    with LocalApiClient(app) as client:
        _, _, _, _, concern_id = _seed_observation_and_concern(app)
        local_bytes = b"L" * 8192
        up_local = client.post(
            "/api/files",
            data={
                "entity_type": "owner_concern",
                "entity_id": concern_id,
                "purpose": "supporting_document",
                "idempotency_key": str(uuid4()),
            },
            files={"file": ("local.txt", local_bytes, "text/plain")},
        )
        assert up_local.status_code == 201, up_local.text

    # Add an R2-backed record directly to verify deduplicated R2 bytes & object count.
    r2_size = 24_576
    r2_sha = "b" * 64
    with sqlite3.connect(db_path) as conn:
        fid = str(uuid4())
        conn.execute(
            "INSERT INTO file_records (id, original_name, media_type, size_bytes, content_sha256, created_at) "
            "VALUES (?, 'r2.png', 'image/png', ?, ?, '2026-12-21T00:00:00+00:00')",
            (fid, r2_size, r2_sha),
        )
        conn.execute(
            "INSERT INTO file_content_locations "
            "(file_id, storage_provider, storage_state, integrity_check_state, local_relative_path, "
            "r2_object_key, provider_etag, encryption_format, kek_id, verified_at) "
            "VALUES (?, 'r2', 'available', 'verified', NULL, ?, 'etag-1', 'epm-evidence-cse-v1', 'kek-1', '2026-12-21T00:00:00+00:00')",
            (fid, f"v1/{uuid4()}/{uuid4()}/blobs/{r2_sha}"),
        )
        conn.commit()

    biz_engine = create_sqlite_engine(db_path)
    measured = measure_logical_usage(biz_engine)
    biz_engine.dispose()
    assert measured.committed_db_bytes > 0
    assert measured.retained_file_bytes == len(local_bytes)
    assert measured.used_bytes == measured.committed_db_bytes + len(local_bytes)
    assert measured.r2_dedup_bytes == r2_size
    assert measured.r2_object_count == 1

    # 2. Verify SourceInspection -> AdminControlService list & detail carry separate SQLite & R2.
    os.chmod(tmp_path, 0o700)
    admin_db = tmp_path / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=application_root())
    admin_engine = create_sqlite_engine(admin_db)
    dep_id = str(uuid4())
    principal_id = str(uuid4())
    op_id = str(uuid4())
    ws_id = str(uuid4())
    rel_id = str(uuid4())
    cd_id = str(uuid4())
    now = 1_700_000_000_000
    with immediate_transaction(admin_engine) as conn:
        bind_deployment(
            conn,
            DeploymentMetadata(
                deployment_id=dep_id,
                public_base_domain="stedana.invalid",
                login_origin="https://login.stedana.invalid",
                registry_generation=1,
                created_at=100,
            ),
            application_directory=application_root(),
        )
        policy, _ = bootstrap_pilot_v1_policy(
            conn, created_at=100, application_directory=application_root()
        )
        conn.execute(
            text(
                "INSERT INTO main.admin_principals ("
                "principal_id, issuer, subject, enabled, session_generation, revision, created_at"
                ") VALUES (:id, 'identity-epmdemo-v1', 'admin-uid', 1, 1, 1, 100)"
            ),
            {"id": principal_id},
        )
        conn.execute(
            text(
                "INSERT INTO main.qualified_releases ("
                "release_id, component, artifact_kind, artifact_digest, artifact_ref, "
                "compatibility_manifest_ref, compatibility_manifest_sha256, "
                "business_schema_revision, access_schema_revision, recovery_schema_revision, "
                "qualification_ref, state, qualified_at, revision"
                ") VALUES ("
                ":id, 'operator', 'oci_image', :digest, 'operator-image:v1', "
                "'manifest-v1', :mhash, 'biz_1', 'access_0001_initial', 'rec_1', "
                "'qual-v1', 'qualified', 100, 1"
                ")"
            ),
            {"id": rel_id, "digest": "d" * 64, "mhash": "f" * 64},
        )
        conn.execute(
            text(
                "INSERT INTO operators (operator_id, workspace_id, display_name, invited_email, "
                "email_key, workspace_slug, issuer, subject, desired_policy_id, desired_access, "
                "setup_state, support_contact, access_epoch, revision, created_at, updated_at) "
                "VALUES (:o, :w, 'Demo A', 'demoa@example.com', 'demoa@example.com', 'demo-a', "
                "'identity-epmdemo-v1', 'sub-1', :p, 'enabled', 'active', 'support@stedana.com', "
                "1, 1, :now, :now)"
            ),
            {"o": op_id, "w": ws_id, "p": policy.policy_id, "now": now},
        )
        conn.execute(
            text(
                "INSERT INTO component_deployments (component_deployment_id, deployment_id, "
                "component, scope_kind, operator_id, workspace_id, desired_release_id, "
                "observed_release_id, state, observation_ref, observed_at, revision) "
                "VALUES (:cd, :d, 'operator', 'workspace', :o, :w, :r, :r, 'applied', 'obs-1', "
                ":now, 1)"
            ),
            {"cd": cd_id, "d": dep_id, "o": op_id, "w": ws_id, "r": rel_id, "now": now},
        )

    reading = SourceObservationReading(
        effective_enabled=True,
        usage_bytes=measured.used_bytes,
        usable_bytes=None,
        source_revision=3,
        observed_at=now,
        sqlite_bytes=measured.committed_db_bytes,
        r2_dedup_bytes=measured.r2_dedup_bytes,
        r2_object_count=measured.r2_object_count,
    )
    control = AdminControlService(
        admin_engine,
        clock=lambda: now,
        issuer="identity-epmdemo-v1",
        application_directory=application_root(),
        source_inspector=lambda _o, _w, _e: reading,
    )
    actor = AdminAuthority(
        deployment_id=dep_id,
        principal_id=principal_id,
        identity_proof_ref="admin-session:s1",
        mfa_verified_at=now,
    )
    intent = CommandIntent(
        kind="refresh_source",
        deployment_id=dep_id,
        scope=WorkspaceScope(operator_id=op_id, workspace_id=ws_id),
        expected_revision=1,
        access_epoch=1,
        payload=RefreshSource(assignment_id=cd_id),
    )
    cmd = AdminCommand(
        operation_id=str(uuid4()),
        idempotency_key=str(uuid4()),
        intent=intent,
        request_hash=semantic_hash(intent),
    )
    outcome = control.execute(actor, cmd)
    assert outcome.state == "succeeded"

    listed = control.list_operators(
        actor,
        ObservationQuery(deployment_id=dep_id, scope=DeploymentScope(), limit=20),
    )
    list_usage = listed.directory.data.items[0].usage.data
    assert list_usage is not None
    assert list_usage.used_bytes == measured.used_bytes
    assert list_usage.sqlite_bytes == measured.committed_db_bytes
    assert list_usage.sqlite_bytes < list_usage.used_bytes
    assert list_usage.r2_dedup_bytes == r2_size
    assert list_usage.r2_object_count == 1

    detailed = control.detail_operator(actor, op_id)
    detail_usage = detailed.operator.usage.data
    assert detail_usage is not None
    assert detail_usage.sqlite_bytes == measured.committed_db_bytes
    assert detail_usage.r2_dedup_bytes == r2_size
    assert detail_usage.r2_object_count == 1
    admin_engine.dispose()


def test_finding_10_lease_and_termination_reads_with_active_attachment(tmp_path):
    """Finding #10: Lease and termination projections accept integrityCheckState on attachments."""
    app, db_path, _ = _setup_workspace_app(tmp_path, use_r2=False)
    with LocalApiClient(app) as client:
        _, _, lease_id, _, _ = _seed_observation_and_concern(app)

        lease_doc = client.post(
            "/api/files",
            data={
                "entity_type": "lease",
                "entity_id": lease_id,
                "purpose": "executed_lease",
                "idempotency_key": str(uuid4()),
            },
            files={"file": ("signed-lease.txt", b"signed lease body", "text/plain")},
        )
        assert lease_doc.status_code == 201, lease_doc.text
        lease_file_id = lease_doc.json()["id"]

        lease_detail = client.get(f"/api/leases/{lease_id}")
        assert lease_detail.status_code == 200, lease_detail.text
        assert lease_detail.json()["files"][0]["id"] == lease_file_id
        assert lease_detail.json()["files"][0]["integrityCheckState"] == "verified"

        lease_list = client.get("/api/leases")
        assert lease_list.status_code == 200, lease_list.text
        listed_lease = next(item for item in lease_list.json() if item["id"] == lease_id)
        assert listed_lease["files"][0]["integrityCheckState"] == "verified"

        term_case = lease_command(
            app.state.lease_service,
            "create_termination_case",
            lease_id,
            TerminationCaseCommand(
                "mutual",
                date(2026, 12, 5),
                date(2026, 12, 20),
                date(2026, 12, 20),
            ),
        )
        case_id = term_case["id"]

        term_doc = client.post(
            "/api/files",
            data={
                "entity_type": "lease_termination_case",
                "entity_id": case_id,
                "purpose": "signed_termination_agreement",
                "idempotency_key": str(uuid4()),
            },
            files={"file": ("termination-notice.txt", b"mutual notice", "text/plain")},
        )
        assert term_doc.status_code == 201, term_doc.text
        term_file_id = term_doc.json()["id"]

        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "UPDATE file_content_locations SET integrity_check_state = 'verification_pending' "
                "WHERE file_id = ?",
                (term_file_id,),
            )
            conn.commit()

        term_list = client.get(f"/api/leases/{lease_id}/termination-cases")
        assert term_list.status_code == 200, term_list.text
        assert term_list.json()[0]["files"][0]["id"] == term_file_id
        assert term_list.json()[0]["files"][0]["integrityCheckState"] == "verification_pending"
