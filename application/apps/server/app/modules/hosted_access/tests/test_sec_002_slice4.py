"""Focused tests for SEC-002 Slice 4: restore reconciliation, export gate, Admin roster & break-glass."""

from __future__ import annotations

import json
import shutil
import socket
import sqlite3
import tempfile
import zipfile
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from app.bootstrap.api import create_app
from app.modules.host_agent.application.auth_routes import (
    ADMIN_SEC002_ROUTES,
    IdentityCookiePolicy,
)
from app.modules.host_agent.infrastructure.auth_projection import _uri_pattern
from app.modules.hosted_access.api.admin_identity import build_admin_identity_app
from app.modules.hosted_access.api.managed_business import ManagedBusinessInputs
from app.modules.hosted_access.application.identity_evidence import (
    IdentityBinding,
    ManagedObservation,
    RecentAuthGrant,
)
from app.modules.hosted_access.application.identity_setup import DAY, MINUTE
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    Claim,
    Drain,
    Enable,
    InitializeDisabled,
    MaintenanceFence,
    SourceCommand,
    VerifyRestoreBinding,
)
from app.modules.hosted_access.infrastructure.central_invitations import CentralInvitations
from app.modules.hosted_access.infrastructure.claim_grant import execute_grant
from app.modules.hosted_access.infrastructure.claim_source import BreakGlassSourceClaim
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.operator_entry import _live_binding
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    LifecycleProof,
    SourceLifecycle,
)
from app.modules.hosted_access.tests.test_identity_contracts import setup as identity_setup
from app.modules.hosted_admin.infrastructure.admin_control import AdminControlService
from app.modules.hosted_admin.infrastructure.break_glass import BREAK_GLASS_COOLDOWN_MS
from app.modules.hosted_admin.infrastructure.member_routing import MemberRoutingService
from app.modules.hosted_admin.infrastructure.policy_bootstrap import bootstrap_pilot_v1_policy
from app.modules.hosted_admin.infrastructure.schema_store import DeploymentMetadata, bind_deployment
from app.modules.workspace.application.service import WorkspaceService
from app.modules.workspace.infrastructure.encrypted_archive import decrypt_archive_to_zip
from app.modules.workspace.infrastructure.hosted_recovery import (
    reconcile_restored_member_profiles,
)
from app.modules.workspace.infrastructure.portable_export import (
    PortableExportConfig,
    PortableExportError,
    StreamedPortableExporter,
    _stream_validate_export_archive,
    _validate_detached_file_schema,
    provision_shared_export_spool,
)
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store, validate_schema
from app.platform.product_migrations import (
    build_file_link_policy_registry,
    validate_latest_schema,
)
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.workspace_guard import FileWorkspaceGuard
from app.workspace_audit import audit_hosted_assignment

pytest_plugins = ("app.modules.hosted_access.tests.test_admin_sessions",)

APP_DIR = Path(__file__).resolve().parents[6]
ISSUER = "identity-epmdemo-v1"
ORIGIN = "https://alpha.epmdemo.xyz"
ADMIN_ORIGIN = "https://admin.stedana.com"
CENTRAL_ORIGIN = "https://login.stedana.com"
COOKIES = IdentityCookiePolicy()


def _h(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _op_headers(cookie: str, *, write: bool = False) -> dict[str, str]:
    headers = {"Cookie": f"{COOKIES.operator}={cookie}"}
    if write:
        headers["Origin"] = ORIGIN
        headers["X-EPM-CSRF"] = DestinationIdentity.csrf_token(cookie)
    return headers


def _admin_headers(cookie: str, csrf: str, *, write: bool = False) -> dict[str, str]:
    headers = {"Cookie": f"{COOKIES.admin}={cookie}"}
    if write:
        headers["Origin"] = ADMIN_ORIGIN
        headers["X-CSRF-Token"] = csrf
    return headers


def _admin_service_actor(binding: IdentityBinding) -> ServiceAuthority:
    return ServiceAuthority(
        deployment_id=binding.deployment_id,
        scope=binding.scope,
        service="admin",
        authenticated_channel_ref="host-agent-identity",
    )


def _make_hosted_operator(
    tmp_path: Path,
    tick: list[int],
    *,
    max_members: int = 5,
    ws_id: str | None = None,
    policy_id: str | None = None,
):
    dep_id, op_id, binding_id = (str(uuid4()) for _ in range(3))
    ws_id = ws_id or str(uuid4())
    scope = WorkspaceScope(operator_id=op_id, workspace_id=ws_id)
    binding = IdentityBinding(
        deployment_id=dep_id,
        scope=scope,
        binding_id=binding_id,
        registered_origin_id=str(uuid4()),
        resource_generation=1,
        issuer=ISSUER,
        subject="primary-sub",
        target_origin=ORIGIN,
        assignment_revision=1,
        access_epoch=1,
    )
    access_db = tmp_path / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=APP_DIR)
    access_engine = create_sqlite_engine(access_db)

    @contextmanager
    def mutation():
        with immediate_transaction(access_engine) as conn:
            yield conn

    class _ProofOwner:
        def verify(self, command, b):
            return LifecycleProof(
                binding=b,
                request_hash=command.reference().request_hash,
                expires_at=tick[0] + 60_000,
                email_key=f"{ISSUER}:primary@example.invalid",
                assignment_revision=1,
            )

    policy = AdmittedWorkspacePolicy(
        policy_id=policy_id or str(uuid4()),
        plan_code="starter" if policy_id is None else "pilot",
        policy_version=1,
        max_units=25 if policy_id is None else None,
        max_members=max_members if policy_id is None else 1,
        storage_mode="unmetered_fair_use",
        usable_bytes=None,
        subscription_lifecycle="active",
        subscription_effective_at=tick[0] - 10_000,
        subscription_expires_at=None,
        policy_revision=1,
        admission_hash="a" * 64,
    )
    lifecycle = SourceLifecycle(
        access_engine,
        mutation=mutation,
        binding=lambda: binding,
        clock=lambda: tick[0],
        proof_owner=_ProofOwner(),
        workspace_guard=FileWorkspaceGuard(tmp_path / "guard.lock"),
        active_unit_count=lambda: 0,
    )
    actor = _admin_service_actor(binding)

    def _run_cmd(kind: str, payload, expected_rev: int):
        intent = CommandIntent(
            deployment_id=dep_id,
            scope=scope,
            kind=kind,
            expected_revision=expected_rev,
            access_epoch=1,
            payload=payload,
        )
        cmd = SourceCommand(
            operation_id=str(uuid4()),
            idempotency_key=str(uuid4()),
            intent=intent,
            request_hash=semantic_hash(intent),
        )
        return lifecycle.execute(actor, cmd)

    _run_cmd(
        "initialize_disabled",
        InitializeDisabled(binding_id=binding_id, policy=policy, assignment_id=str(uuid4())),
        1,
    )
    _run_cmd(
        "claim",
        Claim(
            invitation_id=str(uuid4()),
            verified_identity_ref="claim-1",
            readiness_proof_ref="ready-1",
        ),
        1,
    )
    _run_cmd("enable", Enable(readiness_proof_ref="ready-1"), 2)
    return binding, access_engine, lifecycle


def _seed_member(
    access_engine,
    operator_id: str,
    *,
    role: str,
    email: str,
    subject: str,
    display_name: str,
    now: int,
    status: str = "active",
) -> str:
    mid = str(uuid4())
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.workspace_members ("
                "member_id, operator_id, issuer, subject, email_key, display_name, "
                "role, status, session_generation, invited_by_member_id, joined_at, "
                "removed_at, removed_by_member_id, revision"
                ") VALUES ("
                ":mid, :op, :issuer, :sub, :ek, :name, :role, :status, 1, NULL, :now, "
                ":removed_at, NULL, 1)"
            ),
            {
                "mid": mid,
                "op": operator_id,
                "issuer": ISSUER,
                "sub": subject,
                "ek": f"{ISSUER}:{email}",
                "name": display_name,
                "role": role,
                "status": status,
                "now": now,
                "removed_at": now if status == "removed" else None,
            },
        )
    return mid


def _seed_session(
    access_engine,
    *,
    member_id: str,
    subject: str,
    cookie: str,
    now: int,
    generation: int = 1,
    access_epoch: int = 1,
) -> str:
    session_id = str(uuid4())
    csrf = DestinationIdentity.csrf_token(cookie)
    with immediate_transaction(access_engine) as conn:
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
                ":sh, :ch, :mid, 1, :sub, :hid, :gen, :ep, :now, "
                ":exp, :exp, :now, NULL, :sid, :msid, 1, :rev_until, :rem, 0, 'Browser', NULL)"
            ),
            {
                "sh": _h(cookie),
                "ch": _h(csrf),
                "mid": member_id,
                "sub": subject,
                "hid": str(uuid4()),
                "gen": generation,
                "ep": access_epoch,
                "now": now,
                "exp": now + DAY,
                "sid": session_id,
                "msid": str(uuid4()),
                "rev_until": now + 5 * MINUTE,
                "rem": now + 7 * DAY,
            },
        )
    return session_id


def _sign_recent_grant(
    signer: IdentitySigner,
    binding: IdentityBinding,
    *,
    challenge_id: str,
    session_id: str,
    request_hash: str,
    subject: str,
    now: int,
) -> SecretStr:
    grant = RecentAuthGrant(
        key_id=signer.key_id,
        binding=binding,
        operation_id=challenge_id,
        request_hash=request_hash,
        nonce_hash=_h(challenge_id),
        issued_at=now,
        expires_at=now + 4 * MINUTE,
        session_id=session_id,
        managed=ManagedObservation(
            managed_session_id=str(uuid4()),
            revision=1,
            issuer=binding.issuer,
            subject=subject,
            method="google",
            purpose="operator",
            operator_id=binding.scope.operator_id,
            email_verified=True,
            authenticated_at=now,
            mfa_verified_at=None,
            issued_at=now,
            provider_valid_until=now + 7 * DAY,
            remembered_until=now + 7 * DAY,
            checked_at=now,
            valid_until=now + 5 * MINUTE,
            revoked=False,
        ),
        actor_issuer=binding.issuer,
        actor_subject=subject,
    )
    return signer.sign(grant)


# ---------------------------------------------------------------------------
# 1. Restore reconciliation: epoch fence, transfer cancel, profile alignment
# ---------------------------------------------------------------------------


def test_restore_preserves_removed_member_cancels_open_transfer_and_reconciles_profiles(tmp_path):
    tick = [1_750_000_000_000]
    binding, access_engine, lifecycle = _make_hosted_operator(tmp_path, tick)
    op_id = binding.scope.operator_id
    admin_id = _seed_member(
        access_engine,
        op_id,
        role="administrator",
        email="admin@example.invalid",
        subject="admin-sub",
        display_name="Alex Admin",
        now=tick[0],
    )
    removed_id = _seed_member(
        access_engine,
        op_id,
        role="editor",
        email="former@example.invalid",
        subject="former-sub",
        display_name="Former Editor",
        now=tick[0],
        status="removed",
    )
    primary_cookie = "P" * 43
    admin_cookie = "A" * 43
    primary_sid = _seed_session(
        access_engine, member_id=op_id, subject="primary-sub", cookie=primary_cookie, now=tick[0]
    )
    _seed_session(
        access_engine, member_id=admin_id, subject="admin-sub", cookie=admin_cookie, now=tick[0]
    )

    # Open Primary transfer + active draft lease before restore
    challenge_id = str(uuid4())
    transfer_id = str(uuid4())
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.source_recent_challenges "
                "(challenge_id, session_id, request_hash, created_at, expires_at, consumed_at) "
                "VALUES (:cid, :sid, :rh, :now, :exp, :now)"
            ),
            {
                "cid": challenge_id,
                "sid": primary_sid,
                "rh": "c" * 64,
                "now": tick[0],
                "exp": tick[0] + 60_000,
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.primary_transfer_requests "
                "(transfer_id, operator_id, from_member_id, to_member_id, state, "
                "initiated_challenge_id, accepted_challenge_id, created_at, expires_at, "
                "resolved_at, revision) VALUES ("
                ":tid, :op, :frm, :to, 'pending', :cid, NULL, :now, :exp, NULL, 1)"
            ),
            {
                "tid": transfer_id,
                "op": op_id,
                "frm": op_id,
                "to": admin_id,
                "cid": challenge_id,
                "now": tick[0],
                "exp": tick[0] + DAY,
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.draft_leases "
                "(record_id, session_hash, lease_token_hash, access_epoch, restore_generation, "
                "expires_at, renewed_at) VALUES (:rid, :sh, :lth, 1, 1, :exp, :now)"
            ),
            {
                "rid": str(uuid4()),
                "sh": _h(primary_cookie),
                "lth": _h("lease-1"),
                "exp": tick[0] + 60_000,
                "now": tick[0],
            },
        )

    restore_op_id = str(uuid4())
    source_actor = ServiceAuthority(
        deployment_id=binding.deployment_id,
        scope=binding.scope,
        service="source",
        authenticated_channel_ref="source-local",
    )
    recovery_actor = ServiceAuthority(
        deployment_id=binding.deployment_id,
        scope=binding.scope,
        service="operator_recovery",
        authenticated_channel_ref="recovery-local",
    )

    def _exec(actor, kind, payload, expected_rev, epoch=1):
        intent = CommandIntent(
            deployment_id=binding.deployment_id,
            scope=binding.scope,
            kind=kind,
            expected_revision=expected_rev,
            access_epoch=epoch,
            payload=payload,
        )
        cmd = SourceCommand(
            operation_id=str(uuid4()),
            idempotency_key=str(uuid4()),
            intent=intent,
            request_hash=semantic_hash(intent),
        )
        return lifecycle.execute(actor, cmd)

    r1 = _exec(source_actor, "maintenance_fence", MaintenanceFence(maintenance_id=restore_op_id), 3)
    r2 = _exec(source_actor, "drain", Drain(maintenance_id=restore_op_id), r1.revision)
    r3 = _exec(
        recovery_actor,
        "verify_restore_binding",
        VerifyRestoreBinding(point_id=str(uuid4()), restore_operation_id=restore_op_id),
        r2.revision,
        epoch=2,
    )
    assert r3.result.access_epoch == 2

    with access_engine.connect() as conn:
        live_sessions = conn.scalar(
            text("SELECT count(*) FROM main.access_sessions WHERE revoked_at IS NULL")
        )
        assert live_sessions == 0
        assert conn.scalar(text("SELECT count(*) FROM main.draft_leases")) == 0
        tr = (
            conn.execute(
                text(
                    "SELECT state, resolved_at FROM main.primary_transfer_requests "
                    "WHERE transfer_id=:tid"
                ),
                {"tid": transfer_id},
            )
            .mappings()
            .one()
        )
        assert tr["state"] == "cancelled"
        assert tr["resolved_at"] is not None
        removed_status = conn.scalar(
            text("SELECT status FROM main.workspace_members WHERE member_id=:mid"),
            {"mid": removed_id},
        )
        assert removed_status == "removed"
        validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APP_DIR)

    # Restored business DB snapshot from earlier point: missing Admin, Removed Editor still 'active'
    # with a later created_at (> removed_at) to verify S4-05 timestamp clamping.
    ws_root = tmp_path / "restored-ws"
    ws_service = WorkspaceService(
        LocalConfig(config_path=tmp_path / "c.json", workspace_path=ws_root)
    )
    ws_service.initialize()
    restored_db = ws_service.paths.database
    with closing(sqlite3.connect(restored_db)) as bconn:
        bconn.execute(
            "INSERT INTO workspace_member_profiles "
            "(member_id, display_name, status_label, created_at, updated_at, archived_at) "
            "VALUES (?, ?, 'active', '2099-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00', NULL)",
            (removed_id, "Former Editor"),
        )
        bconn.commit()

    upserted = reconcile_restored_member_profiles(access_engine, restored_db, clock=lambda: tick[0])
    assert upserted == 3
    validate_latest_schema(restored_db)
    with closing(sqlite3.connect(restored_db)) as bconn:
        profiles = {
            row[0]: (row[1], row[2], row[3])
            for row in bconn.execute(
                "SELECT member_id, display_name, status_label, archived_at "
                "FROM workspace_member_profiles"
            ).fetchall()
        }
    assert profiles[op_id][1] == "active"
    assert profiles[admin_id][0] == "Alex Admin"
    assert profiles[admin_id][1] == "active"
    assert profiles[removed_id][1] == "former"
    assert profiles[removed_id][2] is not None
    access_engine.dispose()


# ---------------------------------------------------------------------------
# 2. Hosted portable export gate + PII hygiene validation
# ---------------------------------------------------------------------------


def test_hosted_export_gate_primary_only_and_archive_pii_hygiene(tmp_path):
    tick = [1_750_000_000_000]
    ws_root = tmp_path / "workspace"
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    ws_service = WorkspaceService(LocalConfig(config_path=cfg_path, workspace_path=ws_root))
    manifest = ws_service.initialize()
    binding, access_engine, _lifecycle = _make_hosted_operator(
        tmp_path, tick, ws_id=manifest.workspace_id
    )
    op_id = binding.scope.operator_id
    admin_id = _seed_member(
        access_engine,
        op_id,
        role="administrator",
        email="admin@example.invalid",
        subject="admin-sub",
        display_name="Alex Admin",
        now=tick[0],
    )
    primary_cookie = "P" * 43
    admin_cookie = "A" * 43
    _seed_session(
        access_engine, member_id=op_id, subject="primary-sub", cookie=primary_cookie, now=tick[0]
    )
    _seed_session(
        access_engine, member_id=admin_id, subject="admin-sub", cookie=admin_cookie, now=tick[0]
    )
    reconcile_restored_member_profiles(
        access_engine, ws_service.paths.database, clock=lambda: tick[0]
    )

    # Wire real StreamedPortableExporter
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir(mode=0o700)
    spool_dir = provision_shared_export_spool(tmp_path / "spool", mode=0o1777)
    exporter = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=ws_root,
            scratch_dir=scratch_dir,
            export_spool_dir=spool_dir,
        )
    )

    op_key = Ed25519PrivateKey.generate()
    central_key = Ed25519PrivateKey.generate()
    sock_dir = Path(tempfile.mkdtemp(prefix="epm-s4-"))
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_dir / "op.sock"))
    central_mock = MagicMock()

    try:
        app = create_app(
            cfg_path,
            operator_identity_inputs=OperatorIdentityInputs(
                engine=access_engine,
                binding=lambda: binding,
                signer=IdentitySigner("op-k1", op_key),
                central_key=lambda *_a: central_key.public_key(),
                central=central_mock,
                clock=lambda: tick[0],
                listener=listener,
                relay_uid=0,
                source_origin=ORIGIN,
                central_origin=CENTRAL_ORIGIN,
                support_contact="support@epmdemo.xyz",
                business=ManagedBusinessInputs(readiness=lambda: True, storage=MagicMock()),
                usage_reader=lambda: None,
                export_runner=lambda pp, out: exporter.export(pp, out),
            ),
        )
        with TestClient(app, base_url=ORIGIN) as client:
            # /api/workspace stays permanently forbidden in hosted mode
            ws_resp = client.get("/api/workspace", headers=_op_headers(primary_cookie))
            assert ws_resp.status_code == 403

            # Settings reports export capability accurately by role
            p_settings = client.get("/api/hosted/settings", headers=_op_headers(primary_cookie))
            assert p_settings.status_code == 200
            assert p_settings.json()["canExportWorkspace"] is True

            a_settings = client.get("/api/hosted/settings", headers=_op_headers(admin_cookie))
            assert a_settings.status_code == 200
            assert a_settings.json()["canExportWorkspace"] is False

            # Administrator receives 403 insufficient_role on export
            denied = client.post(
                "/api/hosted/settings/export",
                headers=_op_headers(admin_cookie, write=True),
                json={"passphrase": "correct-horse-battery-staple"},
            )
            assert denied.status_code == 403
            assert denied.json()["detail"]["code"] == "insufficient_role"

            # Primary receives 200 with valid encrypted .epmb archive & strict headers
            ok = client.post(
                "/api/hosted/settings/export",
                headers=_op_headers(primary_cookie, write=True),
                json={"passphrase": "correct-horse-battery-staple"},
            )
            assert ok.status_code == 200
            assert ok.headers["cache-control"] == "no-store"
            assert ok.headers["referrer-policy"] == "no-referrer"
            exported_file = tmp_path / "downloaded.epmb"
            exported_file.write_bytes(ok.content)
            decrypted_zip = tmp_path / "decrypted.zip"
            decrypt_archive_to_zip(exported_file, "correct-horse-battery-staple", decrypted_zip)
            with zipfile.ZipFile(decrypted_zip) as zf:
                names = zf.namelist()
                assert "workspace/database/property-management.sqlite" in names
                assert not any("access.sqlite" in n for n in names)
                extracted_db = tmp_path / "extracted.sqlite"
                extracted_db.write_bytes(zf.read("workspace/database/property-management.sqlite"))
            with closing(sqlite3.connect(extracted_db)) as conn:
                rows = conn.execute(
                    "SELECT member_id, display_name, status_label FROM workspace_member_profiles"
                ).fetchall()
                assert {r[0]: (r[1], r[2]) for r in rows}[admin_id] == ("Alex Admin", "active")
                tables = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                assert "workspace_members" not in tables
                assert "access_meta" not in tables
    finally:
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        access_engine.dispose()


def test_portable_export_validator_rejects_email_in_profiles_and_hosted_tables(tmp_path):
    ws_root = tmp_path / "ws"
    ws_service = WorkspaceService(
        LocalConfig(config_path=tmp_path / "c.json", workspace_path=ws_root)
    )
    ws_service.initialize()
    policy_registry = build_file_link_policy_registry().as_mapping()

    # 1. Tampered DB with '@' email in workspace_member_profiles fails validation
    bad_profile_db = tmp_path / "bad-profile.sqlite"
    shutil.copy2(ws_service.paths.database, bad_profile_db)
    with closing(sqlite3.connect(bad_profile_db)) as conn:
        conn.execute("DROP TABLE workspace_member_profiles")
        conn.execute(
            "CREATE TABLE workspace_member_profiles ("
            "member_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, status_label TEXT NOT NULL, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived_at TEXT)"
        )
        conn.execute(
            "INSERT INTO workspace_member_profiles VALUES (?, 'leak@example.com', 'active', "
            "'2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00', NULL)",
            (str(uuid4()),),
        )
        conn.commit()
    with pytest.raises(PortableExportError):
        _validate_detached_file_schema(bad_profile_db, policy_registry)

    # 2. Tampered DB containing a hosted auth table fails validation
    bad_table_db = tmp_path / "bad-table.sqlite"
    shutil.copy2(ws_service.paths.database, bad_table_db)
    with closing(sqlite3.connect(bad_table_db)) as conn:
        conn.execute("CREATE TABLE access_meta (id INTEGER PRIMARY KEY)")
        conn.commit()
    with pytest.raises(PortableExportError, match="hosted control tables"):
        _validate_detached_file_schema(bad_table_db, policy_registry)

    # 3. Clean export passes _stream_validate_export_archive
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir(mode=0o700)
    spool_dir = provision_shared_export_spool(tmp_path / "spool", mode=0o1777)
    exporter = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=ws_root,
            scratch_dir=scratch_dir,
            export_spool_dir=spool_dir,
        )
    )
    out_epmb = tmp_path / "clean.epmb"
    exporter.export("correct-horse-battery-staple", out_epmb)
    val_dir = tmp_path / "val"
    val_dir.mkdir(mode=0o700)
    contents = _stream_validate_export_archive(
        out_epmb, "correct-horse-battery-staple", val_dir, policy_registry
    )
    assert contents.header["packageType"] == "export"


# ---------------------------------------------------------------------------
# 3. Admin roster + break-glass stage/veto/promote_admin/rebind_email/cancel
# ---------------------------------------------------------------------------


def _build_admin_and_operator_pair(
    composition_fixture,
    tmp_path: Path,
    *,
    ws_id: str | None = None,
    seed_primary_routing: bool = True,
):
    sessions, token, tick, _status, _change = composition_fixture
    sessions.provider.setup = identity_setup()
    dep_id = str(uuid4())
    with immediate_transaction(sessions.engine) as conn:
        bind_deployment(
            conn,
            DeploymentMetadata(
                deployment_id=dep_id,
                public_base_domain="stedana.com",
                login_origin=CENTRAL_ORIGIN,
                registry_generation=1,
                created_at=100,
            ),
            application_directory=APP_DIR,
        )
        policy, _ = bootstrap_pilot_v1_policy(conn, created_at=100, application_directory=APP_DIR)

    binding, access_engine, lifecycle = _make_hosted_operator(
        tmp_path, tick, ws_id=ws_id, policy_id=policy.policy_id
    )
    # Align deployment_id in access_meta & binding with control_meta
    binding = binding.model_copy(update={"deployment_id": dep_id})
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text("UPDATE main.access_meta SET deployment_id=:dep WHERE id=1"),
            {"dep": dep_id},
        )
    lifecycle.binding = lambda: binding
    op_id = binding.scope.operator_id
    ws_id = binding.scope.workspace_id

    with immediate_transaction(sessions.engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.operators ("
                "operator_id, workspace_id, display_name, invited_email, email_key, "
                "workspace_slug, issuer, subject, desired_policy_id, desired_access, "
                "setup_state, support_contact, access_epoch, revision, created_at, updated_at"
                ") VALUES ("
                ":op, :ws, 'Alpha Ops', 'primary@example.invalid', :ek, 'alpha', "
                ":issuer, 'primary-sub', :pol, 'enabled', 'active', 'support@epmdemo.xyz', "
                "1, 1, :now, :now)"
            ),
            {
                "op": op_id,
                "ws": ws_id,
                "ek": f"{ISSUER}:primary@example.invalid",
                "issuer": ISSUER,
                "pol": policy.policy_id,
                "now": tick[0],
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.workspace_subscriptions ("
                "operator_id, workspace_id, desired_policy_id, desired_lifecycle, "
                "desired_effective_at, desired_expires_at, desired_assignment_revision, "
                "authorization_basis, terms_ref, dispatch_status, "
                "effective_policy_id, effective_plan_code, effective_policy_version, "
                "effective_max_units, effective_max_members, effective_storage_mode, "
                "effective_lifecycle, effective_starts_at, effective_expires_at, "
                "effective_policy_revision, effective_receipt_ref, effective_confirmed_at, "
                "created_at, updated_at, revision"
                ") VALUES ("
                ":op, :ws, :pol, 'active', :now, NULL, 1, 'pilot_grant', NULL, 'confirmed', "
                ":pol, 'pilot', 1, NULL, 1, 'unmetered_fair_use', 'active', :now, NULL, 1, "
                "'source-receipt:init', :now, :now, :now, 1)"
            ),
            {"op": op_id, "ws": ws_id, "pol": policy.policy_id, "now": tick[0]},
        )
        if seed_primary_routing:
            conn.execute(
                text(
                    "INSERT INTO main.workspace_member_routing ("
                    "routing_id, operator_id, invite_id, member_id, issuer, subject, "
                    "email_key, role, status, expires_at, reservation_expires_at, "
                    "claimed_at, updated_at, source_revision"
                    ") VALUES ("
                    ":rid, :op, NULL, :mid, :issuer, 'primary-sub', :ek, 'primary', 'active', "
                    "NULL, NULL, :now, :now, 3)"
                ),
                {
                    "rid": str(uuid4()),
                    "op": op_id,
                    "mid": op_id,
                    "issuer": ISSUER,
                    "ek": f"{ISSUER}:primary@example.invalid",
                    "now": tick[0],
                },
            )
        conn.execute(
            text(
                "INSERT INTO main.managed_identity_sessions ("
                "managed_session_id, cookie_hash, purpose, operator_id, issuer, subject, "
                "email_key, method, authenticated_at, mfa_verified_at, provider_valid_until, "
                "remembered_until, revocation_checked_at, revocation_valid_until, issued_at, "
                "revoked_at, revision"
                ") VALUES ("
                ":msid, :ch, 'operator', :op, :issuer, 'primary-sub', :ek, 'google', "
                ":now, NULL, :pvu, :rem, :now, :rvu, :now, NULL, 1)"
            ),
            {
                "msid": str(uuid4()),
                "ch": _h("central-primary-cookie"),
                "op": op_id,
                "issuer": ISSUER,
                "ek": f"{ISSUER}:primary@example.invalid",
                "now": tick[0],
                "pvu": tick[0] + 7 * DAY,
                "rem": tick[0] + 7 * DAY,
                "rvu": tick[0] + 5 * MINUTE,
            },
        )

    def _exec_source(command: SourceCommand):
        return lifecycle.execute(_admin_service_actor(binding), command)

    control = AdminControlService(
        sessions.engine,
        clock=lambda: tick[0],
        issuer=ISSUER,
        application_directory=APP_DIR,
        source_command_executor=_exec_source,
    )
    admin_app = build_admin_identity_app(sessions, admin_control=control)
    routing = MemberRoutingService(sessions.engine, clock=lambda: tick[0])
    return binding, access_engine, lifecycle, control, admin_app, routing, token, tick


def _sign_in_admin(sessions, provider, tick: list[int], token: SecretStr) -> tuple[str, str]:
    now = tick[0]
    proof = provider.verifier.google(token.get_secret_value(), admin=True)
    fresh_proof = proof.model_copy(
        update={
            "authenticated_at": now,
            "mfa_verified_at": now,
            "issued_at": now,
            "expires_at": now + 3_600_000,
        }
    )
    provider.verifier.google = MagicMock(return_value=fresh_proof)
    provider.create_session_cookie.return_value = (
        SecretStr(f"synthetic-cookie-{uuid4().hex}"),
        fresh_proof,
    )
    creds = sessions.sign_in(token)
    return creds.session, creds.csrf


def test_admin_team_roster_and_break_glass_cooldown_veto_and_promote_admin(composition, tmp_path):
    sessions, _token_raw, _tick_raw, _status, _change = composition
    ws_root = tmp_path / "ws"
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    manifest = WorkspaceService(
        LocalConfig(config_path=cfg_path, workspace_path=ws_root)
    ).initialize()
    binding, access_engine, _lifecycle, control, admin_app, routing, token, tick = (
        _build_admin_and_operator_pair(composition, tmp_path, ws_id=manifest.workspace_id)
    )
    op_id = binding.scope.operator_id
    admin_member_id = _seed_member(
        access_engine,
        op_id,
        role="administrator",
        email="alex@example.invalid",
        subject="alex-sub",
        display_name="Alex Admin",
        now=tick[0],
    )
    with immediate_transaction(sessions.engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.workspace_member_routing ("
                "routing_id, operator_id, invite_id, member_id, issuer, subject, "
                "email_key, role, status, expires_at, reservation_expires_at, "
                "claimed_at, updated_at, source_revision"
                ") VALUES ("
                ":rid, :op, NULL, :mid, :issuer, 'alex-sub', :ek, 'administrator', 'active', "
                "NULL, NULL, :now, :now, 4)"
            ),
            {
                "rid": str(uuid4()),
                "op": op_id,
                "mid": admin_member_id,
                "issuer": ISSUER,
                "ek": f"{ISSUER}:alex@example.invalid",
                "now": tick[0],
            },
        )
    primary_cookie = "P" * 43
    admin_member_cookie = "M" * 43
    primary_sid = _seed_session(
        access_engine, member_id=op_id, subject="primary-sub", cookie=primary_cookie, now=tick[0]
    )
    _seed_session(
        access_engine,
        member_id=admin_member_id,
        subject="alex-sub",
        cookie=admin_member_cookie,
        now=tick[0],
    )

    op_key = Ed25519PrivateKey.generate()
    central_key = Ed25519PrivateKey.generate()
    central_signer = IdentitySigner("central-k1", central_key)
    sock_dir = Path(tempfile.mkdtemp(prefix="epm-s4-bg-"))
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_dir / "op.sock"))

    class _CentralStub:
        def sync_member_routing(self, **fields):
            from app.modules.hosted_access.application.handoff_channel import SyncMemberRouting

            return routing.sync(SyncMemberRouting(binding=binding, **fields))

    op_app = create_app(
        cfg_path,
        operator_identity_inputs=OperatorIdentityInputs(
            engine=access_engine,
            binding=lambda: binding,
            signer=IdentitySigner("op-k1", op_key),
            central_key=lambda *_a: central_key.public_key(),
            central=_CentralStub(),
            clock=lambda: tick[0],
            listener=listener,
            relay_uid=0,
            source_origin=ORIGIN,
            central_origin=CENTRAL_ORIGIN,
            support_contact="support@epmdemo.xyz",
            business=ManagedBusinessInputs(readiness=lambda: True, storage=MagicMock()),
        ),
    )

    admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)

    try:
        with (
            TestClient(admin_app, base_url=ADMIN_ORIGIN) as admin_client,
            TestClient(op_app, base_url=ORIGIN) as op_client,
        ):
            # 1. Read-only team routing roster on Admin
            roster = admin_client.get(
                f"/api/admin/operators/{op_id}/team",
                headers=_admin_headers(admin_cookie, admin_csrf),
            )
            assert roster.status_code == 200
            roster_json = roster.json()
            assert roster_json["seats"]["activeCount"] == 2
            assert len(roster_json["routingRoster"]) == 2

            # Guard: rebind_email blocked while an active Administrator exists
            bad_rebind = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "rebind_email",
                    "targetEmail": "other@example.invalid",
                    "reasonRef": "h06-d10-guard",
                    "emergencyOverride": False,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert bad_rebind.status_code == 409
            assert bad_rebind.json()["code"] == "active_administrators_exist"

            # 2. Stage promote_admin break-glass (7-day cooldown)
            stage_idem = str(uuid4())
            staged = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "promote_admin",
                    "targetMemberId": admin_member_id,
                    "reasonRef": "h06-d10-ticket-001",
                    "emergencyOverride": False,
                    "idempotencyKey": stage_idem,
                },
            )
            assert staged.status_code == 201
            bg_id = staged.json()["breakGlassId"]
            assert staged.json()["state"] == "cooldown_pending"

            # Idempotent replay returns 200
            staged_replay = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "promote_admin",
                    "targetMemberId": admin_member_id,
                    "reasonRef": "h06-d10-ticket-001",
                    "emergencyOverride": False,
                    "idempotencyKey": stage_idem,
                },
            )
            assert staged_replay.status_code == 200
            assert staged_replay.json()["replayed"] is True

            # Execute before cooldown expires fails closed (409)
            early = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert early.status_code == 409
            assert early.json()["code"] == "break_glass_cooldown_active"

            # Operator overview surfaces pendingBreakGlass to Primary only
            p_team = op_client.get("/api/hosted/team", headers=_op_headers(primary_cookie))
            assert p_team.status_code == 200
            assert p_team.json()["pendingBreakGlass"]["breakGlassId"] == bg_id

            a_team = op_client.get("/api/hosted/team", headers=_op_headers(admin_member_cookie))
            assert a_team.status_code == 200
            assert a_team.json()["pendingBreakGlass"] is None

            # Non-Primary cannot veto
            bad_veto = op_client.post(
                f"/api/hosted/team/break-glass/{bg_id}/begin-veto",
                headers=_op_headers(admin_member_cookie, write=True),
            )
            assert bad_veto.status_code == 403

            # Primary vetoes with Google step-up
            begin_veto = op_client.post(
                f"/api/hosted/team/break-glass/{bg_id}/begin-veto",
                headers=_op_headers(primary_cookie, write=True),
            )
            assert begin_veto.status_code == 200
            veto_challenge_id = begin_veto.json()["challengeId"]
            veto_req_hash = sha256(
                json.dumps(
                    {
                        "action": "veto_break_glass_transfer",
                        "break_glass_id": bg_id,
                        "operator_id": op_id,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            grant = _sign_recent_grant(
                central_signer,
                binding,
                challenge_id=veto_challenge_id,
                session_id=primary_sid,
                request_hash=veto_req_hash,
                subject="primary-sub",
                now=tick[0],
            )
            veto_resp = op_client.post(
                f"/api/hosted/team/break-glass/{bg_id}/veto",
                headers=_op_headers(primary_cookie, write=True),
                json={
                    "challengeId": veto_challenge_id,
                    "recentAuthGrant": grant.get_secret_value(),
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert veto_resp.status_code == 200
            assert veto_resp.json()["state"] == "vetoed"

            # Even after advancing 7 days, vetoed transfer is permanently blocked
            tick[0] += BREAK_GLASS_COOLDOWN_MS + 10_000
            admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)
            blocked = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert blocked.status_code == 409
            assert blocked.json()["code"] == "break_glass_vetoed"

            # 3. Stage fresh promote_admin and execute after 7-day cooldown
            staged2 = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "promote_admin",
                    "targetMemberId": admin_member_id,
                    "reasonRef": "h06-d10-ticket-002",
                    "emergencyOverride": False,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert staged2.status_code == 201
            bg2_id = staged2.json()["breakGlassId"]

            tick[0] += BREAK_GLASS_COOLDOWN_MS + 10_000
            admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)
            exec_idem = str(uuid4())
            executed = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg2_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": exec_idem},
            )
            assert executed.status_code == 200
            assert executed.json()["state"] == "completed"

            # Idempotent replay of execute
            executed_replay = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg2_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": exec_idem},
            )
            assert executed_replay.status_code == 200
            assert executed_replay.json()["replayed"] is True

            # Verify both stores + full schema validation
            with access_engine.connect() as conn:
                old_row = (
                    conn.execute(
                        text("SELECT status FROM main.workspace_members WHERE member_id=:mid"),
                        {"mid": op_id},
                    )
                    .mappings()
                    .one()
                )
                new_row = (
                    conn.execute(
                        text(
                            "SELECT role, status FROM main.workspace_members WHERE member_id=:mid"
                        ),
                        {"mid": admin_member_id},
                    )
                    .mappings()
                    .one()
                )
                assert old_row["status"] == "removed"
                assert (new_row["role"], new_row["status"]) == ("primary", "active")
                validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APP_DIR)

            with sessions.engine.connect() as conn:
                op_proj = (
                    conn.execute(
                        text("SELECT subject, email_key FROM main.operators WHERE operator_id=:op"),
                        {"op": op_id},
                    )
                    .mappings()
                    .one()
                )
                assert op_proj["subject"] == "alex-sub"
                assert op_proj["email_key"] == f"{ISSUER}:alex@example.invalid"
                live_primary_central = conn.scalar(
                    text(
                        "SELECT count(*) FROM main.managed_identity_sessions "
                        "WHERE operator_id=:op AND subject='primary-sub' AND revoked_at IS NULL"
                    ),
                    {"op": op_id},
                )
                assert live_primary_central == 0
                validate_schema(conn, HostedStore.ADMIN, application_directory=APP_DIR)
    finally:
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        access_engine.dispose()


def test_break_glass_rebind_email_emergency_override_and_cancel(composition, tmp_path):
    sessions, _token_raw, _tick_raw, _status, _change = composition
    binding, access_engine, _lifecycle, _control, admin_app, _routing, token, tick = (
        _build_admin_and_operator_pair(composition, tmp_path)
    )
    op_id = binding.scope.operator_id
    primary_cookie = "P" * 43
    _seed_session(
        access_engine, member_id=op_id, subject="primary-sub", cookie=primary_cookie, now=tick[0]
    )
    admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)

    try:
        with TestClient(admin_app, base_url=ADMIN_ORIGIN) as admin_client:
            # 1. Stage + cancel while cooldown_pending
            st1 = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "rebind_email",
                    "targetEmail": "recovery1@example.invalid",
                    "reasonRef": "h06-d10-cancel-test",
                    "emergencyOverride": False,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert st1.status_code == 201
            bg1_id = st1.json()["breakGlassId"]

            cancelled1 = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg1_id}/cancel",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4()), "reasonRef": "owner-regained-access"},
            )
            assert cancelled1.status_code == 200
            assert cancelled1.json()["state"] == "cancelled"

            with access_engine.connect() as conn:
                assert (
                    conn.scalar(
                        text(
                            "SELECT state FROM main.access_break_glass_notices "
                            "WHERE break_glass_id=:bg"
                        ),
                        {"bg": bg1_id},
                    )
                    == "cancelled"
                )

            # 2. Stage with emergencyOverride=True & execute immediately -> fenced pending_claim + invite token
            st2 = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "rebind_email",
                    "targetEmail": "replacement@example.invalid",
                    "reasonRef": "h06-d10-emergency-003",
                    "emergencyOverride": True,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert st2.status_code == 201
            bg2_id = st2.json()["breakGlassId"]

            ex2 = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg2_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert ex2.status_code == 200
            body = ex2.json()
            assert body["state"] == "pending_claim"
            assert body["accessEpoch"] == 2
            assert isinstance(body["token"], str) and len(body["token"]) >= 32
            assert body["invitationId"]

            # Verify operator fenced & disabled, all sessions revoked
            with access_engine.connect() as conn:
                meta = (
                    conn.execute(
                        text(
                            "SELECT effective_access, access_epoch, subject "
                            "FROM main.access_meta WHERE id=1"
                        )
                    )
                    .mappings()
                    .one()
                )
                assert meta["effective_access"] == "disabled"
                assert meta["access_epoch"] == 2
                assert meta["subject"] is None
                assert (
                    conn.scalar(
                        text("SELECT count(*) FROM main.access_sessions WHERE revoked_at IS NULL")
                    )
                    == 0
                )
                validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APP_DIR)

            # Verify Admin fenced + replacement invitation + revoked central sessions
            with sessions.engine.connect() as conn:
                op = (
                    conn.execute(
                        text(
                            "SELECT setup_state, subject, access_epoch, email_key "
                            "FROM main.operators WHERE operator_id=:op"
                        ),
                        {"op": op_id},
                    )
                    .mappings()
                    .one()
                )
                assert op["setup_state"] == "ready_for_claim"
                assert op["subject"] is None
                assert op["access_epoch"] == 2
                assert op["email_key"] == f"{ISSUER}:replacement@example.invalid"
                assert (
                    conn.scalar(
                        text(
                            "SELECT count(*) FROM main.managed_identity_sessions "
                            "WHERE operator_id=:op AND purpose='operator' AND revoked_at IS NULL"
                        ),
                        {"op": op_id},
                    )
                    == 0
                )
                inv_state = conn.scalar(
                    text("SELECT state FROM main.invitations WHERE invitation_id=:iid"),
                    {"iid": body["invitationId"]},
                )
                assert inv_state == "pending_delivery"
                validate_schema(conn, HostedStore.ADMIN, application_directory=APP_DIR)

            # Cancel while pending_claim revokes the open invitation cleanly
            cancelled2 = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg2_id}/cancel",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert cancelled2.status_code == 200
            assert cancelled2.json()["state"] == "cancelled"
            with sessions.engine.connect() as conn:
                inv_state = conn.scalar(
                    text("SELECT state FROM main.invitations WHERE invitation_id=:iid"),
                    {"iid": body["invitationId"]},
                )
                assert inv_state == "revoked"
                validate_schema(conn, HostedStore.ADMIN, application_directory=APP_DIR)
    finally:
        access_engine.dispose()


def test_break_glass_promote_admin_auto_cancels_if_target_demoted_during_cooldown(
    composition, tmp_path
):
    sessions, _token_raw, _tick_raw, _status, _change = composition
    binding, access_engine, _lifecycle, _control, admin_app, _routing, token, tick = (
        _build_admin_and_operator_pair(composition, tmp_path)
    )
    op_id = binding.scope.operator_id
    admin_member_id = _seed_member(
        access_engine,
        op_id,
        role="administrator",
        email="demoted@example.invalid",
        subject="demoted-sub",
        display_name="Demoted Admin",
        now=tick[0],
    )
    with immediate_transaction(sessions.engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.workspace_member_routing ("
                "routing_id, operator_id, invite_id, member_id, issuer, subject, "
                "email_key, role, status, expires_at, reservation_expires_at, "
                "claimed_at, updated_at, source_revision"
                ") VALUES ("
                ":rid, :op, NULL, :mid, :issuer, 'demoted-sub', :ek, 'administrator', 'active', "
                "NULL, NULL, :now, :now, 4)"
            ),
            {
                "rid": str(uuid4()),
                "op": op_id,
                "mid": admin_member_id,
                "issuer": ISSUER,
                "ek": f"{ISSUER}:demoted@example.invalid",
                "now": tick[0],
            },
        )
    admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)
    try:
        with TestClient(admin_app, base_url=ADMIN_ORIGIN) as admin_client:
            staged = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "promote_admin",
                    "targetMemberId": admin_member_id,
                    "reasonRef": "h06-d10-demote-race",
                    "emergencyOverride": False,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert staged.status_code == 201
            bg_id = staged.json()["breakGlassId"]

            # Target is demoted to editor during cooldown
            with immediate_transaction(sessions.engine) as conn:
                conn.execute(
                    text(
                        "UPDATE main.workspace_member_routing SET role='editor', source_revision=5 "
                        "WHERE operator_id=:op AND member_id=:mid"
                    ),
                    {"op": op_id, "mid": admin_member_id},
                )

            tick[0] += BREAK_GLASS_COOLDOWN_MS + 10_000
            admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)
            res = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert res.status_code == 409
            assert res.json()["code"] == "break_glass_target_ineligible"
            with sessions.engine.connect() as conn:
                state = conn.scalar(
                    text(
                        "SELECT state FROM main.break_glass_primary_transfers "
                        "WHERE break_glass_id=:bg"
                    ),
                    {"bg": bg_id},
                )
                assert state == "cancelled"
                validate_schema(conn, HostedStore.ADMIN, application_directory=APP_DIR)
            with access_engine.connect() as conn:
                op_state = conn.scalar(
                    text(
                        "SELECT state FROM main.access_break_glass_notices WHERE break_glass_id=:bg"
                    ),
                    {"bg": bg_id},
                )
                assert op_state == "cancelled"
                validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APP_DIR)
    finally:
        access_engine.dispose()


# ---------------------------------------------------------------------------
# 4. S4-01..S4-04 regression tests
# ---------------------------------------------------------------------------


def test_auth_projection_uri_pattern_covers_all_admin_sec002_routes():
    import re

    op_id = str(uuid4())
    bg_id = str(uuid4())
    sec002_paths = [
        "/api/admin/operators/{operator_id}/team",
        "/api/admin/operators/{operator_id}/break-glass/stage",
        "/api/admin/operators/{operator_id}/break-glass/{break_glass_id}/execute",
        "/api/admin/operators/{operator_id}/break-glass/{break_glass_id}/cancel",
    ]
    declared = {path for _method, path in ADMIN_SEC002_ROUTES}
    for template in sec002_paths:
        assert template in declared
        pattern = _uri_pattern(template)
        assert "{break_glass_id}" not in pattern
        assert "{operator_id}" not in pattern
        concrete = template.replace("{operator_id}", op_id).replace("{break_glass_id}", bg_id)
        assert re.fullmatch(pattern, concrete), f"Pattern failed to match {concrete}"
        bad = template.replace("{operator_id}", op_id).replace("{break_glass_id}", "not-a-uuid")
        if "{break_glass_id}" in template:
            assert not re.fullmatch(pattern, bad)


def test_hosted_export_default_backup_service_runner_and_maintenance_guard(tmp_path):
    tick = [1_750_000_000_000]
    ws_root = tmp_path / "workspace"
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    ws_service = WorkspaceService(LocalConfig(config_path=cfg_path, workspace_path=ws_root))
    manifest = ws_service.initialize()
    binding, access_engine, _lifecycle = _make_hosted_operator(
        tmp_path, tick, ws_id=manifest.workspace_id
    )
    op_id = binding.scope.operator_id
    primary_cookie = "P" * 43
    _seed_session(
        access_engine, member_id=op_id, subject="primary-sub", cookie=primary_cookie, now=tick[0]
    )
    reconcile_restored_member_profiles(
        access_engine, ws_service.paths.database, clock=lambda: tick[0]
    )

    op_key = Ed25519PrivateKey.generate()
    central_key = Ed25519PrivateKey.generate()
    sock_dir = Path(tempfile.mkdtemp(prefix="epm-s4-defexp-"))
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_dir / "op.sock"))
    in_maintenance = [False]

    try:
        # No custom export_runner override: exercises production _build_export_runner() -> BackupService
        app = create_app(
            cfg_path,
            operator_identity_inputs=OperatorIdentityInputs(
                engine=access_engine,
                binding=lambda: binding,
                signer=IdentitySigner("op-k1", op_key),
                central_key=lambda *_a: central_key.public_key(),
                central=MagicMock(),
                clock=lambda: tick[0],
                listener=listener,
                relay_uid=0,
                source_origin=ORIGIN,
                central_origin=CENTRAL_ORIGIN,
                support_contact="support@epmdemo.xyz",
                business=ManagedBusinessInputs(
                    readiness=lambda: True,
                    storage=MagicMock(),
                    maintenance_active=lambda: in_maintenance[0],
                ),
                usage_reader=lambda: None,
            ),
        )
        with TestClient(app, base_url=ORIGIN) as client:
            in_maintenance[0] = True
            blocked = client.post(
                "/api/hosted/settings/export",
                headers=_op_headers(primary_cookie, write=True),
                json={"passphrase": "correct-horse-battery-staple"},
            )
            assert blocked.status_code == 503
            assert blocked.json()["error"]["code"] == "maintenance_in_progress"

            in_maintenance[0] = False
            ok = client.post(
                "/api/hosted/settings/export",
                headers=_op_headers(primary_cookie, write=True),
                json={"passphrase": "correct-horse-battery-staple"},
            )
            assert ok.status_code == 200
            exported_file = tmp_path / "default-export.epmb"
            exported_file.write_bytes(ok.content)
            decrypted_zip = tmp_path / "default-decrypted.zip"
            decrypt_archive_to_zip(exported_file, "correct-horse-battery-staple", decrypted_zip)
            with zipfile.ZipFile(decrypted_zip) as zf:
                assert "workspace/database/property-management.sqlite" in zf.namelist()
    finally:
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        access_engine.dispose()


def test_break_glass_rebind_email_end_to_end_claim_and_reenable(composition, tmp_path):
    from app.modules.host_agent.infrastructure.identity_relay import IdentityRelayCall

    sessions, _token_raw, _tick_raw, _status, _change = composition
    ws_root = tmp_path / "ws"
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    manifest = WorkspaceService(
        LocalConfig(config_path=cfg_path, workspace_path=ws_root)
    ).initialize()
    binding, access_engine, _lifecycle, _control, admin_app, _routing, token, tick = (
        _build_admin_and_operator_pair(composition, tmp_path, ws_id=manifest.workspace_id)
    )
    op_id = binding.scope.operator_id

    # Seed a provisioning_jobs row so we verify real hosted workspaces with provisioning_jobs work too.
    with immediate_transaction(sessions.engine) as conn:
        prov_op_id = str(uuid4())
        rel_id = str(uuid4())
        cd_id = str(uuid4())
        conn.execute(
            text(
                "INSERT INTO main.qualified_releases ("
                "release_id, component, artifact_kind, artifact_digest, artifact_ref, "
                "compatibility_manifest_ref, compatibility_manifest_sha256, "
                "business_schema_revision, access_schema_revision, recovery_schema_revision, "
                "qualification_ref, state, qualified_at, revision"
                ") VALUES ("
                ":rid, 'operator', 'oci_image', :dig, 'op-img:v1', 'compat:v1', :dig, "
                "'biz_1', 'access_0001_initial', 'rec_1', 'qual:1', 'qualified', :now, 1)"
            ),
            {"rid": rel_id, "dig": "a" * 64, "now": tick[0]},
        )
        conn.execute(
            text(
                "INSERT INTO main.component_deployments ("
                "component_deployment_id, deployment_id, component, scope_kind, "
                "operator_id, workspace_id, desired_release_id, observed_release_id, "
                "operation_id, state, observation_ref, observed_at, revision"
                ") VALUES ("
                ":cd, :dep, 'operator', 'workspace', :op, :ws, :rid, :rid, "
                "NULL, 'applied', 'obs:1', :now, 1)"
            ),
            {
                "cd": cd_id,
                "dep": binding.deployment_id,
                "op": op_id,
                "ws": binding.scope.workspace_id,
                "rid": rel_id,
                "now": tick[0],
            },
        )
        conn.execute(
            text("UPDATE main.operators SET setup_state='pending' WHERE operator_id=:op"),
            {"op": op_id},
        )
        conn.execute(
            text(
                "INSERT INTO main.operations ("
                "operation_id, operator_id, component_deployment_id, kind, idempotency_key, "
                "request_hash, request_json, actor_principal_id, system_actor, "
                "expected_revision, access_epoch, state, effect_reference, result_json, "
                "error_code, created_at, updated_at, revision"
                ") VALUES ("
                ":op_id, :op, :cd, 'provision', :key, :hash, '{}', NULL, 'provision-worker', "
                "1, 1, 'pending', NULL, NULL, NULL, :now, :now, 1)"
            ),
            {
                "op_id": prov_op_id,
                "op": op_id,
                "cd": cd_id,
                "key": f"prov-{op_id}",
                "hash": "b" * 64,
                "now": tick[0],
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.provisioning_jobs ("
                "operation_id, deployment_id, profile, operator_id, workspace_id, host_id, "
                "mode, assignment_revision, access_epoch, release_id, seed_digest, "
                "authorization_ref, stage, state, attempt, next_due_at, lease_owner, "
                "lease_until, fence, last_reason, revision"
                ") VALUES ("
                ":op_id, :dep, 'hosted', :op, :ws, :hid, 'automatic', 1, 1, :rid, NULL, "
                "'auth:1', 'activate', 'succeeded', 1, NULL, NULL, NULL, 1, NULL, 1)"
            ),
            {
                "op_id": prov_op_id,
                "dep": binding.deployment_id,
                "op": op_id,
                "ws": binding.scope.workspace_id,
                "hid": str(uuid4()),
                "rid": rel_id,
            },
        )
        conn.execute(
            text(
                "UPDATE main.operations SET state='succeeded', result_json=:res, revision=2 "
                "WHERE operation_id=:op_id"
            ),
            {
                "res": json.dumps(
                    {"version": 1, "resource_id": op_id, "revision": 1, "state": "active"}
                ),
                "op_id": prov_op_id,
            },
        )
        conn.execute(
            text("UPDATE main.operators SET setup_state='active' WHERE operator_id=:op"),
            {"op": op_id},
        )

    admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)
    central_key = Ed25519PrivateKey.generate()
    central_signer = IdentitySigner("central-k1", central_key)
    live_binding = _live_binding(binding, access_engine)

    @contextmanager
    def _mut():
        with immediate_transaction(access_engine) as conn:
            yield conn

    live_lifecycle = SourceLifecycle(
        access_engine,
        mutation=_mut,
        binding=live_binding,
        clock=lambda: tick[0],
    )

    class _MockInputs:
        engine = access_engine

        @staticmethod
        def central_key(_b, _iss, _kid):
            return central_key.public_key()

        @staticmethod
        def clock():
            return tick[0]

    class _DirectDirectory:
        def execute_control(self, cmd: SourceCommand, proof=None):
            call = IdentityRelayCall(method="execute", command=cmd, claim_proof=proof)
            return execute_grant(
                live_lifecycle, _MockInputs, _admin_service_actor(live_lifecycle.binding()), call
            )

        def original_control(self, cmd: SourceCommand):
            return live_lifecycle.original(
                _admin_service_actor(live_lifecycle.binding()), cmd.reference()
            )

    try:
        with TestClient(admin_app, base_url=ADMIN_ORIGIN) as admin_client:
            st = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "rebind_email",
                    "targetEmail": "replacement@example.invalid",
                    "reasonRef": "h06-d10-e2e-rebind",
                    "emergencyOverride": True,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert st.status_code == 201
            bg_id = st.json()["breakGlassId"]

            ex = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert ex.status_code == 200
            inv_id = ex.json()["invitationId"]
            raw_token = ex.json()["token"]
            assert ex.json()["state"] == "pending_claim"

        b_after = live_binding()
        assert b_after.access_epoch == 2
        assert b_after.subject is None

        attempt_id = str(uuid4())
        managed_id = str(uuid4())
        central_cookie = SecretStr("C" * 43)
        with immediate_transaction(sessions.engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.managed_identity_sessions ("
                    "managed_session_id, cookie_hash, purpose, operator_id, issuer, subject, "
                    "email_key, method, authenticated_at, mfa_verified_at, provider_valid_until, "
                    "remembered_until, revocation_checked_at, revocation_valid_until, issued_at, "
                    "revoked_at, revision"
                    ") VALUES ("
                    ":msid, :ch, 'operator', :op, :issuer, 'replacement-sub', :ek, 'google', "
                    ":now, NULL, :pvu, :rem, :now, :rvu, :now, NULL, 1)"
                ),
                {
                    "msid": managed_id,
                    "ch": _h(central_cookie.get_secret_value()),
                    "op": op_id,
                    "issuer": ISSUER,
                    "ek": f"{ISSUER}:replacement@example.invalid",
                    "now": tick[0],
                    "pvu": tick[0] + 7 * DAY,
                    "rem": tick[0] + 7 * DAY,
                    "rvu": tick[0] + 5 * MINUTE,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO main.login_attempts ("
                    "attempt_id, purpose, operator_id, parent_managed_session_id, "
                    "completed_managed_session_id, source_attempt_id, source_browser_hash, "
                    "central_browser_hash, method, email_key, target_origin, return_path, "
                    "confirmed_request_hash, delivery_attempts, last_delivery_at, "
                    "last_delivery_code, state, created_at, expires_at, revision"
                    ") VALUES ("
                    ":aid, 'operator_login', :op, NULL, :msid, :said, :sbh, :cbh, 'google', "
                    ":ek, :origin, '/', NULL, 0, NULL, NULL, 'completed', :now, :exp, 1)"
                ),
                {
                    "aid": attempt_id,
                    "op": op_id,
                    "msid": managed_id,
                    "said": str(uuid4()),
                    "sbh": _h("src-browser-1"),
                    "cbh": _h("browser-1"),
                    "ek": f"{ISSUER}:replacement@example.invalid",
                    "origin": "https://alpha.stedana.com",
                    "now": tick[0],
                    "exp": tick[0] + 10 * MINUTE,
                },
            )

        with immediate_transaction(sessions.engine) as conn:
            conn.execute(
                text("UPDATE main.operators SET workspace_slug='alpha' WHERE operator_id=:op"),
                {"op": op_id},
            )
        live_lifecycle.binding = lambda: live_binding().model_copy(
            update={"target_origin": "https://alpha.stedana.com"}
        )

        readiness = MagicMock()
        readiness.ready.return_value = True
        inv_service = CentralInvitations(
            sessions.engine,
            None,
            clock=lambda: tick[0],
            readiness=readiness,
            source_claim=BreakGlassSourceClaim(
                sessions.engine, _DirectDirectory(), central_signer, lambda: tick[0]
            ),
        )
        inv_service.automatic = MagicMock()
        claim_result = inv_service.claim(
            attempt_id, managed_id, inv_id, SecretStr(raw_token), central_cookie=central_cookie
        )
        assert claim_result["kind"] == "claim"
        assert claim_result["result_id"] == inv_id

        with access_engine.connect() as conn:
            meta = (
                conn.execute(
                    text(
                        "SELECT effective_access, access_epoch, subject, email_key "
                        "FROM main.access_meta"
                    )
                )
                .mappings()
                .one()
            )
            assert meta["effective_access"] == "enabled"
            assert meta["access_epoch"] == 2
            assert meta["subject"] == "replacement-sub"
            assert meta["email_key"] == f"{ISSUER}:replacement@example.invalid"
            members = (
                conn.execute(
                    text("SELECT member_id, subject, role, status FROM main.workspace_members")
                )
                .mappings()
                .all()
            )
            by_sub = {m["subject"]: (m["role"], m["status"], m["member_id"]) for m in members}
            assert by_sub["primary-sub"][1] == "removed"
            assert by_sub["replacement-sub"][:2] == ("primary", "active")
            new_primary_mid = by_sub["replacement-sub"][2]
            assert (
                conn.scalar(
                    text(
                        "SELECT count(*) FROM main.workspace_members "
                        "WHERE role='primary' AND status='active'"
                    )
                )
                == 1
            )
            validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APP_DIR)

        with sessions.engine.connect() as conn:
            bg_row = (
                conn.execute(
                    text(
                        "SELECT state, resolved_at FROM main.break_glass_primary_transfers "
                        "WHERE break_glass_id=:bg"
                    ),
                    {"bg": bg_id},
                )
                .mappings()
                .one()
            )
            assert bg_row["state"] == "completed"
            assert bg_row["resolved_at"] is not None
            op_row = (
                conn.execute(
                    text("SELECT setup_state, subject FROM main.operators WHERE operator_id=:op"),
                    {"op": op_id},
                )
                .mappings()
                .one()
            )
            assert (op_row["setup_state"], op_row["subject"]) == ("active", "replacement-sub")
            routing_rows = (
                conn.execute(
                    text(
                        "SELECT member_id, subject, role, status FROM main.workspace_member_routing "
                        "WHERE operator_id=:op"
                    ),
                    {"op": op_id},
                )
                .mappings()
                .all()
            )
            routing_by_sub = {
                r["subject"]: (r["role"], r["status"], r["member_id"]) for r in routing_rows
            }
            assert routing_by_sub["primary-sub"][1] == "removed"
            assert routing_by_sub["replacement-sub"] == ("primary", "active", new_primary_mid)
            validate_schema(conn, HostedStore.ADMIN, application_directory=APP_DIR)
    finally:
        access_engine.dispose()


def test_break_glass_promote_admin_reconciles_profile_drafts_audit_and_unrouted_central_session(
    composition, tmp_path
):
    sessions, _token_raw, _tick_raw, _status, _change = composition
    ws_root = tmp_path / "ws"
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    ws_service = WorkspaceService(LocalConfig(config_path=cfg_path, workspace_path=ws_root))
    manifest = ws_service.initialize()
    # Omit old Primary from workspace_member_routing to test S4-04 unrouted central revocation!
    binding, access_engine, _init_lc, _control, admin_app, routing, token, tick = (
        _build_admin_and_operator_pair(
            composition, tmp_path, ws_id=manifest.workspace_id, seed_primary_routing=False
        )
    )
    op_id = binding.scope.operator_id
    admin_member_id = _seed_member(
        access_engine,
        op_id,
        role="administrator",
        email="alex@example.invalid",
        subject="alex-sub",
        display_name="Alex Admin",
        now=tick[0],
    )
    with immediate_transaction(sessions.engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.workspace_member_routing ("
                "routing_id, operator_id, invite_id, member_id, issuer, subject, "
                "email_key, role, status, expires_at, reservation_expires_at, "
                "claimed_at, updated_at, source_revision"
                ") VALUES ("
                ":rid, :op, NULL, :mid, :issuer, 'alex-sub', :ek, 'administrator', 'active', "
                "NULL, NULL, :now, :now, 4)"
            ),
            {
                "rid": str(uuid4()),
                "op": op_id,
                "mid": admin_member_id,
                "issuer": ISSUER,
                "ek": f"{ISSUER}:alex@example.invalid",
                "now": tick[0],
            },
        )
    primary_cookie = "P" * 43
    _seed_session(
        access_engine, member_id=op_id, subject="primary-sub", cookie=primary_cookie, now=tick[0]
    )
    reconcile_restored_member_profiles(
        access_engine, ws_service.paths.database, clock=lambda: tick[0]
    )
    draft_id = str(uuid4())

    op_key = Ed25519PrivateKey.generate()
    central_key = Ed25519PrivateKey.generate()
    sock_dir = Path(tempfile.mkdtemp(prefix="epm-s4-p04-"))
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_dir / "op.sock"))

    class _CentralStub:
        def sync_member_routing(self, **fields):
            from app.modules.hosted_access.application.handoff_channel import SyncMemberRouting

            return routing.sync(SyncMemberRouting(binding=binding, **fields))

    op_app = create_app(
        cfg_path,
        operator_identity_inputs=OperatorIdentityInputs(
            engine=access_engine,
            binding=lambda: binding,
            signer=IdentitySigner("op-k1", op_key),
            central_key=lambda *_a: central_key.public_key(),
            central=_CentralStub(),
            clock=lambda: tick[0],
            listener=listener,
            relay_uid=0,
            source_origin=ORIGIN,
            central_origin=CENTRAL_ORIGIN,
            support_contact="support@epmdemo.xyz",
            business=ManagedBusinessInputs(readiness=lambda: True, storage=MagicMock()),
        ),
    )
    _control.source_command_executor = lambda cmd: op_app.state.hosted_source_lifecycle.execute(
        _admin_service_actor(binding), cmd
    )
    admin_cookie, admin_csrf = _sign_in_admin(sessions, sessions.provider, tick, token)

    try:
        with (
            TestClient(op_app, base_url=ORIGIN) as op_client,
            TestClient(admin_app, base_url=ADMIN_ORIGIN) as admin_client,
        ):
            # Create a real Tier-2 active recovery draft owned by old Primary
            lease_tok = "L" * 43
            assert (
                op_client.post(
                    f"/api/hosted/drafts/{draft_id}/lease",
                    headers=_op_headers(primary_cookie, write=True),
                    json={"token": lease_tok, "expectedRevision": 0},
                ).status_code
                == 200
            )
            assert (
                op_client.put(
                    f"/api/operator/recovery/{draft_id}",
                    headers={
                        **_op_headers(primary_cookie, write=True),
                        "X-EPM-Draft-Lease": lease_tok,
                    },
                    json={
                        "formKey": "task.create",
                        "schemaVersion": 1,
                        "payload": {"title": "Old Primary Draft", "notes": "discard me"},
                        "expectedRevision": 0,
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code
                == 200
            )

            st = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/stage",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={
                    "targetKind": "promote_admin",
                    "targetMemberId": admin_member_id,
                    "reasonRef": "h06-d10-s4-04",
                    "emergencyOverride": True,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert st.status_code == 201
            bg_id = st.json()["breakGlassId"]

            ex = admin_client.post(
                f"/api/admin/operators/{op_id}/break-glass/{bg_id}/execute",
                headers=_admin_headers(admin_cookie, admin_csrf, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert ex.status_code == 200
            assert ex.json()["state"] == "completed"

        with closing(sqlite3.connect(ws_service.paths.database)) as bconn:
            old_prof = bconn.execute(
                "SELECT status_label, archived_at FROM workspace_member_profiles WHERE member_id=?",
                (op_id,),
            ).fetchone()
            assert old_prof is not None
            assert old_prof[0] == "former"
            assert old_prof[1] is not None
            draft_status = bconn.execute(
                "SELECT status FROM operator_recovery_records WHERE id=?",
                (draft_id,),
            ).fetchone()
            assert draft_status is not None and draft_status[0] == "discarded"

        with sessions.engine.connect() as conn:
            live_old = conn.scalar(
                text(
                    "SELECT count(*) FROM main.managed_identity_sessions "
                    "WHERE operator_id=:op AND subject='primary-sub' AND revoked_at IS NULL"
                ),
                {"op": op_id},
            )
            assert live_old == 0
            validate_schema(conn, HostedStore.ADMIN, application_directory=APP_DIR)

        checks = audit_hosted_assignment(
            ws_root,
            access_db=tmp_path / "access.sqlite",
            admin_db=Path(sessions.engine.url.database),
            application_directory=APP_DIR,
        )
        failed = [c for c in checks if c.status == "failed"]
        assert not failed, f"Unexpected audit failures: {failed}"
    finally:
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        access_engine.dispose()
