"""Focused tests for SEC-002 Slice 2: multi-member auth split, capabilities, drafts, audit, 409."""

from __future__ import annotations

import json
import shutil
import socket
import tempfile
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from app.bootstrap.api import create_app
from app.modules.host_agent.application.auth_routes import (
    ADMIN_SEC002_ROUTES,
    IdentityCookiePolicy,
    SharedIdentityManifest,
)
from app.modules.host_agent.infrastructure.identity_relay import (
    SOURCE_ACTIONS,
    IdentityRelayCall,
    _reply_model,
)
from app.modules.hosted_access.api.managed_business import (
    ManagedBusinessInputs,
    _AdmittedSession,
    _verify_commit_session,
)
from app.modules.hosted_access.application.handoff_channel import (
    ActivateMemberRouting,
    ActivateMemberRoutingReply,
    ReserveMemberRouting,
    ReserveMemberRoutingReply,
    SyncMemberRouting,
    SyncMemberRoutingEntry,
    SyncMemberRoutingReply,
    check_reply,
)
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.identity_setup import DAY, MINUTE
from app.modules.hosted_access.application.identity_states import LIVE_SESSION_CAP
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    BreakGlassPrimaryTransfer,
    CancelBreakGlassPrimaryTransfer,
    Claim,
    Enable,
    InitializeDisabled,
    Revoke,
    SourceCommand,
    StageBreakGlassPrimaryTransfer,
)
from app.modules.hosted_access.infrastructure.central_attempts import digest
from app.modules.hosted_access.infrastructure.central_session_authority import (
    CentralSessionAuthority,
)
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.handoff_channel import CentralHandoffDispatch
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
)
from app.modules.hosted_access.infrastructure.operator_security import OperatorSecurity
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    LifecycleProof,
    SourceLifecycle,
)
from app.modules.hosted_access.infrastructure.source_sessions import (
    AuthorizedMember,
    InsufficientRoleError,
    SourceSessions,
)
from app.modules.hosted_access.tests.test_handoff import (
    admin_actor,
    fill_slots,
    sign_in,
)
from app.modules.operator.domain.models import (
    MAX_ACTIVE_RECOVERY_PER_MEMBER,
    MAX_ACTIVE_RECOVERY_WORKSPACE,
)
from app.modules.operator.infrastructure.schema_validation import validate_operator_recovery_data
from app.modules.workspace.application.service import WorkspaceService
from app.platform.actor_context import (
    InsufficientCapabilityError,
    OperatorActor,
    operator_actor_scope,
    required_capabilities_scope,
)
from app.platform.config import LocalConfig
from app.platform.conflict_attribution import (
    conflict_database_scope,
    infer_conflict_entity,
    resolve_conflict_attribution,
)
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store
from app.platform.product_migrations import validate_latest_schema
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.workspace_guard import FileWorkspaceGuard

pytest_plugins = (
    "app.modules.hosted_access.tests.central_fixtures",
    "app.modules.hosted_access.tests.test_handoff",
)

APP_DIR = Path(__file__).resolve().parents[6]
NOW_MS = 1_795_000_000_000
ISSUER = "identity-epmdemo-v1"
ORIGIN = "https://alpha.epmdemo.xyz"
CENTRAL_ORIGIN = "https://login.epmdemo.xyz"
COOKIES = IdentityCookiePolicy()


def _h(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _insert_member(
    conn,
    *,
    operator_id: str,
    member_id: str | None = None,
    issuer: str = ISSUER,
    subject: str,
    email: str,
    display_name: str,
    role: str,
    status: str = "active",
    invited_by: str | None = None,
    removed_at: int | None = None,
    removed_by: str | None = None,
) -> str:
    mid = member_id or str(uuid4())
    conn.execute(
        text(
            "INSERT INTO main.workspace_members ("
            "member_id, operator_id, issuer, subject, email_key, display_name, role, status, "
            "session_generation, invited_by_member_id, joined_at, removed_at, "
            "removed_by_member_id, revision"
            ") VALUES ("
            ":mid, :op, :issuer, :subject, :ek, :name, :role, :status, "
            "1, :by, :now, :removed_at, :removed_by, 1)"
        ),
        {
            "mid": mid,
            "op": operator_id,
            "issuer": issuer,
            "subject": subject,
            "ek": f"{issuer}:{email}",
            "name": display_name,
            "role": role,
            "status": status,
            "by": invited_by,
            "now": NOW_MS,
            "removed_at": removed_at,
            "removed_by": removed_by,
        },
    )
    return mid


def _insert_session(
    conn,
    *,
    cookie: str,
    member_id: str,
    subject: str,
    now: int = NOW_MS,
    member_gen: int = 1,
    session_gen: int = 1,
    epoch: int = 1,
) -> str:
    session_id = str(uuid4())
    csrf = DestinationIdentity.csrf_token(cookie)
    conn.execute(
        text(
            "INSERT INTO main.access_sessions ("
            "session_hash, csrf_hash, member_id, member_session_generation, actor_subject, "
            "handoff_id, generation, access_epoch, issued_at, expires_at, managed_valid_until, "
            "last_seen_at, revoked_at, session_id, managed_session_id, "
            "managed_observation_revision, revocation_valid_until, remembered_until, remembered, "
            "display_label, renewed_from_session_id"
            ") VALUES ("
            ":sh, :ch, :mid, :mgen, :sub, :hid, :gen, :epoch, :now, :exp, :exp, :now, NULL, "
            ":sid, :msid, 1, :fresh, :rem, 1, 'Chrome', NULL)"
        ),
        {
            "sh": digest(cookie),
            "ch": digest(csrf),
            "mid": member_id,
            "mgen": member_gen,
            "sub": subject,
            "hid": str(uuid4()),
            "gen": session_gen,
            "epoch": epoch,
            "now": now,
            "exp": now + 7 * DAY,
            "fresh": now + 5 * MINUTE,
            "rem": now + 29 * DAY,
            "sid": session_id,
            "msid": str(uuid4()),
        },
    )
    return session_id


def _seed_profile(biz_engine, *, member_id: str, display_name: str, status_label: str = "active"):
    archived_at = "2026-12-29T00:00:00+00:00" if status_label == "former" else None
    with immediate_transaction(biz_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO workspace_member_profiles ("
                "member_id, display_name, status_label, created_at, updated_at, archived_at"
                ") VALUES ("
                ":mid, :name, :label, '2026-12-29T00:00:00+00:00', "
                "'2026-12-29T00:00:00+00:00', :archived_at)"
            ),
            {
                "mid": member_id,
                "name": display_name,
                "label": status_label,
                "archived_at": archived_at,
            },
        )


def _sign_in_member(handoffs_tuple, *, subject: str, email: str, member_id: str):
    """Authenticate an arbitrary team member via Central Login + Destination redeem."""
    service, tick, binding, owner, central, _ = handoffs_tuple
    opened = owner.begin("/properties")
    attempt, browser = service.attempts.start(opened.attempt.attempt_id, method="google")
    tick[0] += 1000
    proof = service.provider.complete_google.return_value[1].model_copy(
        update={
            "subject": subject,
            "email_key": f"{binding.issuer}:{email}",
            "authenticated_at": tick[0],
            "issued_at": tick[0],
            "expires_at": tick[0] + 14 * DAY,
        }
    )
    service.provider.complete_google.return_value = (SecretStr("cookie"), proof)
    completed = service.complete_google(
        attempt, browser, SecretStr("tok-" + subject), remembered=True
    )
    issued = central.issue_google(attempt, browser, completed.cookie)
    completion = owner.redeem(issued.token, opened.challenge.get_secret_value(), central)
    assert completion.receipt.actor_subject == subject
    assert completion.receipt.member_id == member_id
    return completion


# ---------------------------------------------------------------------------
# 1. Multi-Member Auth Split, Per-Member 16-Session Cap & Scoped Revocation
# ---------------------------------------------------------------------------


def test_multi_member_auth_split_per_member_cap_and_scoped_sign_out(handoffs):
    service, tick, binding, owner, central, _ = handoffs
    op_id = binding.scope.operator_id
    editor_sub = "editor-sub-42"
    editor_email = "editor@example.invalid"

    # Seed active Editor in both access.sqlite and admin.sqlite routing table
    with immediate_transaction(owner.engine) as conn:
        editor_id = _insert_member(
            conn,
            operator_id=op_id,
            issuer=binding.issuer,
            subject=editor_sub,
            email=editor_email,
            display_name="Ed Editor",
            role="editor",
            invited_by=op_id,
        )
    with immediate_transaction(service.engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.workspace_member_routing ("
                "routing_id, operator_id, invite_id, member_id, issuer, subject, email_key, "
                "role, status, expires_at, reservation_expires_at, claimed_at, updated_at, "
                "source_revision"
                ") VALUES ("
                ":rid, :op, NULL, :mid, :issuer, :sub, :ek, 'editor', 'active', "
                "NULL, NULL, :now, :now, 1)"
            ),
            {
                "rid": str(uuid4()),
                "op": op_id,
                "mid": editor_id,
                "issuer": binding.issuer,
                "sub": editor_sub,
                "ek": f"{binding.issuer}:{editor_email}",
                "now": tick[0],
            },
        )

    # 1. Both Primary and Editor sign in via full Central Login -> Handoff -> Destination redeem
    primary_login = sign_in(handoffs)
    editor_login = _sign_in_member(
        handoffs, subject=editor_sub, email=editor_email, member_id=editor_id
    )
    primary_cookie = primary_login.session.get_secret_value()
    editor_cookie = editor_login.session.get_secret_value()
    editor_csrf = editor_login.csrf.get_secret_value()

    sessions = SourceSessions(owner)
    lifecycle = SourceLifecycle(
        owner.engine,
        mutation=owner.mutation,
        binding=owner.binding,
        clock=owner.clock,
    )
    authority = CentralSessionAuthority(central, service.provider)
    central.source.original_control.side_effect = lambda command: lifecycle.original(
        admin_actor(owner), command.reference()
    )
    central_channel = MagicMock()
    central_channel.reconcile_revocation.side_effect = lambda cmd: authority.reconcile_revocation(
        binding, cmd
    )
    central_channel.refresh_status.side_effect = lambda b, sid, mid: authority.observe(b, sid, mid)
    security = OperatorSecurity(owner, sessions, lifecycle, central_channel)

    # 2. OperatorSecurity.session() produces distinct identity markers per member
    p_proj = security.session(primary_cookie)
    e_proj = security.session(editor_cookie)
    assert p_proj["identity"] != e_proj["identity"]

    # 3. Non-Primary member status refresh works via CentralSessionAuthority.observe()
    tick[0] += 6 * MINUTE
    refreshed, _, member = sessions.authorize_member_read_with_restore_and_refresh(
        editor_cookie, central_channel
    )
    assert refreshed.member_id == editor_id
    assert member.role == "editor"

    # 4. Per-member LIVE_SESSION_CAP (16): filling all 16 slots for Primary does NOT cap Editor!
    assert LIVE_SESSION_CAP == 16
    fill_slots(owner, count=LIVE_SESSION_CAP - 1)
    # Primary is now at 16/16; Editor has only 1/16 and can still sign in!
    editor_login_2 = _sign_in_member(
        handoffs, subject=editor_sub, email=editor_email, member_id=editor_id
    )
    assert len(security.devices(editor_cookie)) == 2
    sessions.authorize_read_with_refresh(primary_cookie, central_channel)
    assert len(security.devices(primary_cookie)) == LIVE_SESSION_CAP
    # Verify Primary's device list contains ZERO of Editor's sessions
    primary_device_ids = {d["sessionId"] for d in security.devices(primary_cookie)}
    assert editor_login.receipt.session_id not in primary_device_ids
    assert editor_login_2.receipt.session_id not in primary_device_ids

    # 5. Editor cannot revoke Primary's device via selection='other'
    with pytest.raises(ProviderDenied):
        security.sign_out(
            editor_cookie,
            editor_csrf,
            str(uuid4()),
            "p" * 43,
            selection="other",
            device=primary_login.receipt.session_id,
        )

    # 6. Editor "Sign out all devices" revokes ONLY Editor's sessions; Primary stays signed in!
    sign_out_op = str(uuid4())
    sign_out_key = "q" * 43
    assert security.sign_out(
        editor_cookie,
        editor_csrf,
        sign_out_op,
        sign_out_key,
        selection="all",
    )
    # S2-01 regression: check_sign_out() with an unknown cookie must not raise TypeError
    assert security.check_sign_out(
        sign_out_op,
        sign_out_key,
        cookie="U" * 43,
        selection="all",
    ) == ("confirmed", False)
    with pytest.raises(ProviderDenied):
        sessions.authorize(editor_cookie)
    with pytest.raises(ProviderDenied):
        sessions.authorize(editor_login_2.session.get_secret_value())
    # Primary session still valid AND Primary's managed_identity_sessions row still unrevoked!
    p_still_valid = sessions.authorize_read_with_refresh(primary_cookie, central_channel)
    assert p_still_valid.member_id == op_id
    with service.engine.connect() as conn:
        revoked_subs = set(
            conn.execute(
                text(
                    "SELECT subject FROM main.managed_identity_sessions WHERE revoked_at IS NOT NULL"
                )
            ).scalars()
        )
        assert revoked_subs == {editor_sub}


# ---------------------------------------------------------------------------
# 2. Relay & Ingress Allowlists (auth_routes v5, identity_relay, handoff_channel)
# ---------------------------------------------------------------------------


def test_relay_and_ingress_sec002_contracts():
    # SharedIdentityManifest v5 accepts exact ADMIN_SEC002_ROUTES
    manifest = SharedIdentityManifest(
        component_id=str(uuid4()),
        artifact_sha256=_h("art"),
        private_endpoint_id=str(uuid4()),
        central_origin="https://login.epmdemo.xyz",
        admin_origin="https://admin.epmdemo.xyz",
        owning_login_origin="https://login.epmdemo.xyz",
        route_policy="separate_exact_host_method_allowlists_v5",
        admin_routes=ADMIN_SEC002_ROUTES,
    )
    assert ("GET", "/api/admin/operators/{operator_id}/team") in manifest.admin_routes
    assert ("POST", "/api/admin/operators/{operator_id}/break-glass/stage") in manifest.admin_routes

    # SOURCE_ACTIONS includes all 3 break-glass actions and IdentityRelayCall validates them
    for action in (
        "stage_break_glass_primary_transfer",
        "break_glass_primary_transfer",
        "cancel_break_glass_primary_transfer",
    ):
        assert action in SOURCE_ACTIONS

    scope = WorkspaceScope(operator_id=str(uuid4()), workspace_id=str(uuid4()))
    dep_id = str(uuid4())
    for payload in (
        StageBreakGlassPrimaryTransfer(
            break_glass_id=str(uuid4()),
            target_kind="promote_admin",
            target_member_id=str(uuid4()),
            cooldown_ends_at=NOW_MS + 7 * DAY,
        ),
        BreakGlassPrimaryTransfer(
            break_glass_id=str(uuid4()),
            target_kind="rebind_email",
            emergency_override=True,
        ),
        CancelBreakGlassPrimaryTransfer(break_glass_id=str(uuid4())),
    ):
        intent = CommandIntent(
            deployment_id=dep_id,
            scope=scope,
            kind=payload.action,
            expected_revision=1,
            access_epoch=1,
            payload=payload,
        )
        call = IdentityRelayCall(
            method="execute",
            command=SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="bg-" + payload.action,
                intent=intent,
                request_hash=semantic_hash(intent),
            ),
        )
        assert call.command.intent.kind == payload.action

    # ReserveMemberRouting / ActivateMemberRouting / SyncMemberRouting relay dispatch + check_reply
    binding = IdentityBinding(
        deployment_id=dep_id,
        scope=scope,
        binding_id=str(uuid4()),
        resource_generation=1,
        access_epoch=1,
        assignment_revision=1,
        registered_origin_id=str(uuid4()),
        target_origin=ORIGIN,
        issuer=ISSUER,
        subject="sub-primary",
    )
    routing_handler = MagicMock()
    reserve_req = ReserveMemberRouting(
        binding=binding,
        invite_id=str(uuid4()),
        email_key=f"{ISSUER}:new@example.com",
        role="editor",
        expires_at=NOW_MS + 7 * DAY,
        source_revision=2,
    )
    reserve_reply = ReserveMemberRoutingReply(
        routing_id=str(uuid4()), reservation_expires_at=NOW_MS + MINUTE
    )
    routing_handler.reserve.return_value = reserve_reply

    activate_req = ActivateMemberRouting(
        binding=binding,
        invite_id=reserve_req.invite_id,
        member_id=str(uuid4()),
        issuer=ISSUER,
        subject="sub-new",
        email_key=f"{ISSUER}:new@example.com",
        role="editor",
        claimed_at=NOW_MS,
        source_revision=3,
    )
    activate_reply = ActivateMemberRoutingReply(routing_id=reserve_reply.routing_id)
    routing_handler.activate.return_value = activate_reply

    sync_req = SyncMemberRouting(
        binding=binding,
        entries=(
            SyncMemberRoutingEntry(
                member_id=activate_req.member_id,
                issuer=ISSUER,
                subject="sub-new",
                email_key=f"{ISSUER}:new@example.com",
                role="editor",
                status="active",
                claimed_at=NOW_MS,
                source_revision=3,
            ),
        ),
    )
    sync_reply = SyncMemberRoutingReply(applied_count=1)
    routing_handler.sync.return_value = sync_reply

    dispatch = CentralHandoffDispatch(MagicMock(), lambda: binding, member_routing=routing_handler)
    for req, expected_reply, expected_model in (
        (reserve_req, reserve_reply, ReserveMemberRoutingReply),
        (activate_req, activate_reply, ActivateMemberRoutingReply),
        (sync_req, sync_reply, SyncMemberRoutingReply),
    ):
        reply = dispatch(req, deadline=float("inf"))
        assert reply == expected_reply
        assert _reply_model(req) is expected_model
        assert check_reply(req, reply)


# ---------------------------------------------------------------------------
# 3. End-to-End Hosted Capability Enforcement, Commit Guards, Preferences,
#    Private Drafts, Bootstrap, Batched Audit & 409 Conflict Attribution
# ---------------------------------------------------------------------------


class _AllowStorage:
    @contextmanager
    def reserve(self, _size, *, write=False):
        yield MagicMock(status_code=None)


def _build_hosted_test_app(tmp_path: Path):
    dep_id, op_id, ws_id, pol_id = (str(uuid4()) for _ in range(4))
    bind_id, origin_id = str(uuid4()), str(uuid4())
    ws_root = tmp_path / "workspace"
    cfg_path = tmp_path / "workspace.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    ws_service = WorkspaceService(
        LocalConfig(config_path=cfg_path, workspace_path=ws_root),
        application_directory=APP_DIR,
    )
    ws_service.initialize(in_place=True, assigned_id=UUID(ws_id))

    access_db = tmp_path / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=APP_DIR)
    access_engine = create_sqlite_engine(access_db)
    scope = WorkspaceScope(operator_id=op_id, workspace_id=ws_id)
    binding = IdentityBinding(
        deployment_id=dep_id,
        scope=scope,
        binding_id=bind_id,
        resource_generation=1,
        access_epoch=1,
        assignment_revision=1,
        registered_origin_id=origin_id,
        target_origin=ORIGIN,
        issuer=ISSUER,
        subject="sub-primary",
    )

    class _ProofOwner:
        def verify(self, command, b):
            return LifecycleProof(
                binding=b,
                request_hash=command.reference().request_hash,
                expires_at=NOW_MS + 60_000,
                email_key=f"{ISSUER}:primary@example.com",
                assignment_revision=1,
            )

    @contextmanager
    def _mut():
        with immediate_transaction(access_engine) as conn:
            yield conn

    lifecycle = SourceLifecycle(
        access_engine,
        mutation=_mut,
        binding=lambda: binding,
        clock=lambda: NOW_MS,
        proof_owner=_ProofOwner(),
        workspace_guard=FileWorkspaceGuard(tmp_path / "ws.guard"),
        active_unit_count=lambda: 0,
    )
    admin = ServiceAuthority(
        deployment_id=dep_id, scope=scope, service="admin", authenticated_channel_ref="test"
    )
    init_intent = CommandIntent[InitializeDisabled](
        deployment_id=dep_id,
        scope=scope,
        kind="initialize_disabled",
        expected_revision=1,
        access_epoch=1,
        payload=InitializeDisabled(
            binding_id=bind_id,
            policy=AdmittedWorkspacePolicy(
                policy_id=pol_id,
                plan_code="starter",
                policy_version=1,
                max_units=20,
                max_members=5,
                storage_mode="unmetered_fair_use",
                usable_bytes=None,
                subscription_lifecycle="active",
                subscription_effective_at=NOW_MS,
                subscription_expires_at=None,
                policy_revision=1,
                admission_hash=_h("starter"),
            ),
            assignment_id=str(uuid4()),
        ),
    )
    lifecycle.execute(
        admin,
        SourceCommand(
            operation_id=str(uuid4()),
            idempotency_key="init",
            intent=init_intent,
            request_hash=semantic_hash(init_intent),
        ),
        email_key=f"{ISSUER}:primary@example.com",
    )
    for kind, rev, payload in (
        (
            "claim",
            1,
            Claim(
                invitation_id=str(uuid4()),
                verified_identity_ref="id:sub-primary",
                readiness_proof_ref="ready:1",
            ),
        ),
        ("enable", 2, Enable(readiness_proof_ref="ready:1")),
    ):
        intent = CommandIntent(
            deployment_id=dep_id,
            scope=scope,
            kind=kind,
            expected_revision=rev,
            access_epoch=1,
            payload=payload,
        )
        lifecycle.execute(
            admin,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key=kind,
                intent=intent,
                request_hash=semantic_hash(intent),
            ),
        )

    # Seed Administrator, Editor, Reader, and Removed members + profiles + sessions
    cookies = {
        "primary": "A" * 43,
        "administrator": "B" * 43,
        "editor": "C" * 43,
        "reader": "D" * 43,
    }
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "UPDATE main.workspace_members SET display_name='Pat Primary', revision=2 "
                "WHERE member_id=:mid"
            ),
            {"mid": op_id},
        )
        admin_id = _insert_member(
            conn,
            operator_id=op_id,
            subject="sub-admin",
            email="admin@example.com",
            display_name="Alex Admin",
            role="administrator",
            invited_by=op_id,
        )
        editor_id = _insert_member(
            conn,
            operator_id=op_id,
            subject="sub-editor",
            email="editor@example.com",
            display_name="Ed Editor",
            role="editor",
            invited_by=op_id,
        )
        reader_id = _insert_member(
            conn,
            operator_id=op_id,
            subject="sub-reader",
            email="reader@example.com",
            display_name="Ray Reader",
            role="reader",
            invited_by=op_id,
        )
        removed_id = _insert_member(
            conn,
            operator_id=op_id,
            subject="sub-former",
            email="former@example.com",
            display_name="Fran Former",
            role="editor",
            status="removed",
            invited_by=op_id,
            removed_at=NOW_MS,
            removed_by=op_id,
        )
        member_ids = {
            "primary": op_id,
            "administrator": admin_id,
            "editor": editor_id,
            "reader": reader_id,
            "removed": removed_id,
        }
        for role_name, sub in (
            ("primary", "sub-primary"),
            ("administrator", "sub-admin"),
            ("editor", "sub-editor"),
            ("reader", "sub-reader"),
        ):
            _insert_session(
                conn,
                cookie=cookies[role_name],
                member_id=member_ids[role_name],
                subject=sub,
            )

    biz_engine = create_sqlite_engine(ws_service.paths.database)
    try:
        for role_name, name, label in (
            ("primary", "Pat Primary", "active"),
            ("administrator", "Alex Admin", "active"),
            ("editor", "Ed Editor", "active"),
            ("reader", "Ray Reader", "active"),
            ("removed", "Fran Former", "former"),
        ):
            _seed_profile(
                biz_engine, member_id=member_ids[role_name], display_name=name, status_label=label
            )
    finally:
        biz_engine.dispose()

    sock_dir = Path(tempfile.mkdtemp(prefix="epm-", dir="/tmp"))
    sock_path = sock_dir / "op.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_path))
    signer = IdentitySigner("op-key", Ed25519PrivateKey.generate())
    central_priv = Ed25519PrivateKey.generate()
    recovery_mock = MagicMock()
    recovery_mock.detect_runtime_mode.return_value = MagicMock(
        mode="normal", reason=None, interrupted_restore_id=None, pending_acceptance_id=None
    )
    recovery_mock.observe.return_value = MagicMock(
        items=(),
        freshness=MagicMock(model_dump=lambda **_: {"state": "known"}),
        model_dump=lambda **_: {"items": []},
    )
    recovery_mock.read_protection_status.return_value = MagicMock(
        protection_state="healthy",
        last_point_id=str(uuid4()),
        last_captured_at=NOW_MS,
        last_verified_at=NOW_MS,
        last_checked_at=NOW_MS,
        dirty_since=None,
        last_error_code=None,
    )
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    app = create_app(
        cfg_path,
        web_build_path=web_dir,
        operator_identity_inputs=OperatorIdentityInputs(
            engine=access_engine,
            binding=lambda: binding,
            signer=signer,
            central_key=lambda *_args: central_priv.public_key(),
            central=MagicMock(),
            clock=lambda: NOW_MS,
            listener=listener,
            relay_uid=0,
            source_origin=ORIGIN,
            central_origin=CENTRAL_ORIGIN,
            support_contact="support@epmdemo.xyz",
            usage_reader=lambda: None,
            business=ManagedBusinessInputs(
                readiness=lambda: True, storage=_AllowStorage(), files=True
            ),
            evidence_verifier=lambda: {"verified": 0, "remainingPending": 0},
            evidence_integrity_reader=lambda: {"pending": 0, "missing": 0, "quarantined": 0},
            recovery_service=recovery_mock,
        ),
    )
    return app, access_engine, ws_service.paths.database, member_ids, cookies, listener, sock_dir


def _headers(cookie: str, *, write: bool = False) -> dict[str, str]:
    hdrs = {"Cookie": f"{COOKIES.operator}={cookie}"}
    if write:
        hdrs["Origin"] = ORIGIN
        hdrs["X-EPM-CSRF"] = DestinationIdentity.csrf_token(cookie)
    return hdrs


def test_role_enforcement_preferences_drafts_audit_and_conflict_attribution(tmp_path: Path):
    app, access_engine, biz_db, member_ids, cookies, listener, sock_dir = _build_hosted_test_app(
        tmp_path
    )
    try:
        with TestClient(app, base_url=ORIGIN) as client:
            # 1. Bootstrap returns currentMember with role & sorted capabilities
            r_boot = client.get("/api/operator/bootstrap", headers=_headers(cookies["reader"]))
            assert r_boot.status_code == 200, r_boot.text
            r_member = r_boot.json()["currentMember"]
            assert r_member["memberId"] == member_ids["reader"]
            assert r_member["displayName"] == "Ray Reader"
            assert r_member["role"] == "reader"
            assert "preferences.self.write" in r_member["capabilities"]
            assert "portfolio.write" not in r_member["capabilities"]

            # 2. Reader can read business records & save own preferences, but CANNOT write business/evidence/drafts
            assert (
                client.get("/api/properties", headers=_headers(cookies["reader"])).status_code
                == 200
            )
            shared_pref_key = str(uuid4())
            pref_payload = {
                "appearance": "dark",
                "destinationOrder": [
                    "home",
                    "properties",
                    "owners",
                    "renters",
                    "leasing",
                    "money",
                    "maintenance",
                    "providers",
                    "settings",
                ],
                "hiddenDestinationIds": [],
                "expectedRevision": 0,
                "idempotencyKey": shared_pref_key,
            }
            r_pref = client.put(
                "/api/operator/preferences",
                headers=_headers(cookies["reader"], write=True),
                json=pref_payload,
            )
            assert r_pref.status_code == 200, r_pref.text
            assert r_pref.json()["appearance"] == "dark"

            # S2-07 regression: Primary reusing Reader's idempotencyKey with identical payload -> 409
            p_pref_collision = client.put(
                "/api/operator/preferences",
                headers=_headers(cookies["primary"], write=True),
                json=pref_payload,
            )
            assert p_pref_collision.status_code == 409, p_pref_collision.text

            # Primary's preferences remain untouched ('light') because preferences are per-member!
            p_pref = client.get("/api/operator/preferences", headers=_headers(cookies["primary"]))
            assert p_pref.status_code == 200
            assert p_pref.json()["appearance"] == "light"

            # Reader blocked on business write, verify-evidence, recovery list, draft lease, and restore
            prop_body = {
                "displayName": "Oak Home",
                "propertyType": "single_family_home",
                "addressLine1": "100 Oak St",
                "city": "Austin",
                "region": "TX",
                "postalCode": "78701",
                "countryCode": "US",
                "timeZone": "America/Chicago",
                "ownerships": [{"ownerKind": "local_operator"}],
                "expectedPropertyRevision": 0,
                "idempotencyKey": str(uuid4()),
            }
            r_write = client.post(
                "/api/properties",
                headers=_headers(cookies["reader"], write=True),
                json=prop_body,
            )
            assert r_write.status_code == 403
            assert r_write.json()["detail"]["code"] == "insufficient_role"

            r_verify = client.post(
                "/api/hosted/settings/verify-evidence",
                headers=_headers(cookies["reader"], write=True),
            )
            assert r_verify.status_code == 403
            assert r_verify.json()["detail"]["code"] == "insufficient_role"

            r_settings = client.get("/api/hosted/settings", headers=_headers(cookies["reader"]))
            assert r_settings.status_code == 200
            assert r_settings.json()["evidenceIntegrity"]["canRetryVerification"] is False

            r_rec = client.get("/api/operator/recovery", headers=_headers(cookies["reader"]))
            assert r_rec.status_code == 403
            assert r_rec.json()["detail"]["code"] == "insufficient_role"

            r_lease = client.post(
                f"/api/hosted/drafts/{uuid4()}/lease",
                headers=_headers(cookies["reader"], write=True),
                json={"token": "T" * 43, "expectedRevision": 0},
            )
            assert r_lease.status_code == 403
            assert r_lease.json()["detail"]["code"] == "insufficient_role"

            # 3. Editor creates a property (201) and can call verify-evidence, but is denied Admin/Primary ops
            e_create = client.post(
                "/api/properties",
                headers=_headers(cookies["editor"], write=True),
                json=prop_body,
            )
            assert e_create.status_code == 201, e_create.text
            prop_id = e_create.json()["id"]

            e_verify = client.post(
                "/api/hosted/settings/verify-evidence",
                headers=_headers(cookies["editor"], write=True),
            )
            assert e_verify.status_code == 200

            e_cat = client.post(
                "/api/provider-categories",
                headers=_headers(cookies["editor"], write=True),
                json={
                    "displayName": "Solar Maintenance",
                    "displayOrder": 99,
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert e_cat.status_code == 403
            assert e_cat.json()["detail"]["code"] == "insufficient_role"

            # 4. Administrator CAN create provider categories, CANNOT access /api/hosted/recovery/*
            a_cat = client.post(
                "/api/provider-categories",
                headers=_headers(cookies["administrator"], write=True),
                json={
                    "displayName": "Solar Maintenance",
                    "displayOrder": 99,
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert a_cat.status_code == 201, a_cat.text

            a_restore = client.get(
                "/api/hosted/recovery/points",
                headers=_headers(cookies["administrator"]),
            )
            assert a_restore.status_code == 403
            assert a_restore.json()["detail"]["code"] == "insufficient_role"

            # S2-04 regression: /api/hosted/recovery/resume preserves 403 insufficient_role & 401
            a_resume = client.post(
                "/api/hosted/recovery/resume",
                headers=_headers(cookies["administrator"], write=True),
                json={"challenge_id": str(uuid4())},
            )
            assert a_resume.status_code == 403, a_resume.text
            assert a_resume.json()["detail"]["code"] == "insufficient_role"

            unauth_resume = client.post(
                "/api/hosted/recovery/resume",
                headers={"Origin": ORIGIN},
                json={"challenge_id": str(uuid4())},
            )
            assert unauth_resume.status_code == 401, unauth_resume.text

            p_resume_missing = client.post(
                "/api/hosted/recovery/resume",
                headers=_headers(cookies["primary"], write=True),
                json={"challenge_id": str(uuid4())},
            )
            assert p_resume_missing.status_code == 403
            assert p_resume_missing.json()["error"]["code"] == "preview_unavailable"

            # Primary CAN access /api/hosted/recovery/points
            p_restore = client.get(
                "/api/hosted/recovery/points",
                headers=_headers(cookies["primary"]),
            )
            assert p_restore.status_code == 200

            # 5. Batched audit actorDisplayName & actorStatus (Ed Editor)
            hist = client.get(
                f"/api/audit/events/property/{prop_id}",
                headers=_headers(cookies["reader"]),
            )
            assert hist.status_code == 200
            events = hist.json()["events"]
            assert len(events) >= 1
            assert events[0]["actorKind"] == "hosted_operator"
            assert events[0]["actorReference"] == member_ids["editor"]
            assert events[0]["actorDisplayName"] == "Ed Editor"
            assert events[0]["actorStatus"] == "active"

            # 6. 409 conflict attribution includes lastUpdatedByDisplayName & lastUpdatedAt
            stale_patch = client.patch(
                f"/api/properties/{prop_id}",
                headers=_headers(cookies["primary"], write=True),
                json={
                    "displayName": "Stale Rename",
                    "expectedPropertyRevision": 99,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert stale_patch.status_code == 409, stale_patch.text
            detail = stale_patch.json()["detail"]
            assert detail["lastUpdatedByDisplayName"] == "Ed Editor"
            assert "lastUpdatedAt" in detail

            # 7. Private drafts: Editor claims lease & saves draft; Admin cannot read or lease Editor's active draft
            draft_id = str(uuid4())
            lease_tok = "L" * 43
            e_lease = client.post(
                f"/api/hosted/drafts/{draft_id}/lease",
                headers=_headers(cookies["editor"], write=True),
                json={"token": lease_tok, "expectedRevision": 0},
            )
            assert e_lease.status_code == 200, e_lease.text
            e_save = client.put(
                f"/api/operator/recovery/{draft_id}",
                headers={
                    **_headers(cookies["editor"], write=True),
                    "X-EPM-Draft-Lease": lease_tok,
                },
                json={
                    "formKey": "task.create",
                    "schemaVersion": 1,
                    "payload": {"title": "Call plumber", "notes": "Urgent"},
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert e_save.status_code == 200, e_save.text
            assert (
                client.get(
                    f"/api/operator/recovery/{draft_id}",
                    headers=_headers(cookies["administrator"]),
                ).status_code
                == 403
            )
            assert (
                client.post(
                    f"/api/hosted/drafts/{draft_id}/lease",
                    headers=_headers(cookies["administrator"], write=True),
                    json={"token": "M" * 43, "expectedRevision": 1, "takeover": True},
                ).status_code
                == 403
            )

            # 8. Orphaned outcome_unknown draft owned by removed member IS visible/leasable by Admin, NOT Editor!
            orphan_id = str(uuid4())
            biz_engine = create_sqlite_engine(biz_db)
            try:
                with immediate_transaction(biz_engine) as conn:
                    conn.execute(
                        text(
                            "INSERT INTO operator_recovery_records ("
                            "id, form_key, schema_version, payload_json, revision, status, "
                            "source_kind, source_id, base_source_revision, attempt_key, "
                            "request_fingerprint, receipt_json, saved_at, expires_at, owner_member_id"
                            ") VALUES ("
                            ':id, \'task.create\', 1, \'{"notes":"x","title":"Orphan"}\', '
                            "2, 'outcome_unknown', NULL, NULL, NULL, :ak, :fp, NULL, "
                            "'2026-12-29T00:00:00+00:00', '2027-01-28T00:00:00+00:00', :owner)"
                        ),
                        {
                            "id": orphan_id,
                            "ak": str(uuid4()),
                            "fp": _h("orphan"),
                            "owner": member_ids["removed"],
                        },
                    )
            finally:
                biz_engine.dispose()

            assert (
                client.get(
                    "/api/operator/recovery?orphaned=true",
                    headers=_headers(cookies["editor"]),
                ).status_code
                == 403
            )
            a_orphans = client.get(
                "/api/operator/recovery?orphaned=true",
                headers=_headers(cookies["administrator"]),
            )
            assert a_orphans.status_code == 200
            assert [item["id"] for item in a_orphans.json()["items"]] == [orphan_id]
            a_orphan_lease = client.post(
                f"/api/hosted/drafts/{orphan_id}/lease",
                headers=_headers(cookies["administrator"], write=True),
                json={"token": "N" * 43, "expectedRevision": 2},
            )
            assert a_orphan_lease.status_code == 200, a_orphan_lease.text

            # 9. Mid-flight downgrade Editor -> Reader aborts commit inside ManagedBusiness._commit_guards()!
            original_create = app.state.portfolio_service.create_property

            def _downgrade_mid_flight(*args, **kwargs):
                with immediate_transaction(access_engine) as conn:
                    conn.execute(
                        text(
                            "UPDATE main.workspace_members SET role='reader', revision=revision+1 "
                            "WHERE member_id=:mid"
                        ),
                        {"mid": member_ids["editor"]},
                    )
                return original_create(*args, **kwargs)

            app.state.portfolio_service.create_property = _downgrade_mid_flight
            try:
                downgraded_write = client.post(
                    "/api/properties",
                    headers=_headers(cookies["editor"], write=True),
                    json={
                        **prop_body,
                        "displayName": "Blocked Mid-Flight",
                        "addressLine1": "200 Oak St",
                        "idempotencyKey": str(uuid4()),
                    },
                )
                assert downgraded_write.status_code == 403, downgraded_write.text
                assert downgraded_write.json()["detail"]["code"] == "insufficient_role"
            finally:
                app.state.portfolio_service.create_property = original_create

            # Confirm Blocked Mid-Flight was NOT committed to SQLite!
            props = client.get("/api/properties", headers=_headers(cookies["primary"])).json()
            names = [item["displayName"] for item in props.get("items", props)]
            assert "Blocked Mid-Flight" not in names

            # Restore Editor role and remove test orphan raw row before schema validation
            biz_engine = create_sqlite_engine(biz_db)
            try:
                with immediate_transaction(biz_engine) as conn:
                    conn.execute(
                        text("DELETE FROM operator_recovery_records WHERE id=:id"),
                        {"id": orphan_id},
                    )
            finally:
                biz_engine.dispose()
        validate_latest_schema(biz_db, application_directory=APP_DIR)
    finally:
        listener.close()
        shutil.rmtree(sock_dir, ignore_errors=True)
        access_engine.dispose()


def test_per_member_50_and_workspace_250_recovery_capacity_validation(tmp_path: Path):
    ws_root = tmp_path / "cap_ws"
    ws_svc = WorkspaceService(
        LocalConfig(config_path=tmp_path / "cap.json", workspace_path=ws_root),
        application_directory=APP_DIR,
    )
    ws_svc.initialize(in_place=True)
    biz_engine = create_sqlite_engine(ws_svc.paths.database)
    member_a = str(uuid4())
    try:
        # 51 active drafts for a single member fails Tier-2 validate_operator_recovery_data
        with immediate_transaction(biz_engine) as conn:
            for idx in range(MAX_ACTIVE_RECOVERY_PER_MEMBER + 1):
                conn.execute(
                    text(
                        "INSERT INTO operator_recovery_records ("
                        "id, form_key, schema_version, payload_json, revision, status, "
                        "source_kind, source_id, base_source_revision, attempt_key, "
                        "request_fingerprint, receipt_json, saved_at, expires_at, owner_member_id"
                        ") VALUES ("
                        ":id, 'task.create', 1, '{\"title\":\"t\"}', 1, 'active', "
                        "NULL, NULL, NULL, NULL, NULL, NULL, "
                        "'2026-12-29T00:00:00+00:00', '2027-01-28T00:00:00+00:00', :owner)"
                    ),
                    {"id": str(uuid4()), "owner": member_a},
                )
        with biz_engine.connect() as conn:
            with pytest.raises(Exception, match="Retained Operator recovery data is invalid"):
                validate_operator_recovery_data(conn)
        assert MAX_ACTIVE_RECOVERY_PER_MEMBER == 50
        assert MAX_ACTIVE_RECOVERY_WORKSPACE == 250
    finally:
        biz_engine.dispose()


def _iter_api_routes(app):
    """Yield every effective APIRoute, expanding FastAPI's lazy _IncludedRouter wrappers."""
    from fastapi.routing import APIRoute

    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "effective_route_contexts"):
            yield from route.effective_route_contexts()


def test_all_hosted_business_routes_have_capability_guard(tmp_path: Path):
    """Defense-in-depth: every business route under BUSINESS_ROOTS has a capability guard."""
    from app.modules.hosted_access.api.middleware import BUSINESS_ROOTS, FORBIDDEN_PREFIXES

    ws_root = tmp_path / "route_audit_ws"
    cfg_path = tmp_path / "route_audit.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    ws_svc = WorkspaceService(
        LocalConfig(config_path=cfg_path, workspace_path=ws_root),
        application_directory=APP_DIR,
    )
    ws_svc.initialize(in_place=True)
    web_dir = tmp_path / "web_audit"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(cfg_path, web_build_path=web_dir)

    # Recovery routes enforce capability inside OperatorService (own vs orphan reconcile)
    service_enforced = {
        "/api/operator/recovery",
        "/api/operator/recovery/{record_id}",
        "/api/operator/recovery/{record_id}/return",
        "/api/operator/recovery/{record_id}/reconcile",
        "/api/operator/feedback",
    }
    unguarded: list[str] = []
    checked = 0
    for route in _iter_api_routes(app):
        if not route.path.startswith("/api/"):
            continue
        root = route.path.split("/")[2]
        if root not in BUSINESS_ROOTS:
            continue
        if any(
            route.path == prefix or route.path.startswith(prefix + "/")
            for prefix in FORBIDDEN_PREFIXES
        ):
            continue
        if route.path in service_enforced:
            continue
        checked += 1
        dep_modules = {getattr(dep.call, "__module__", "") for dep in route.dependant.dependencies}
        if (
            "app.platform.actor_context" not in dep_modules
            and "app.bootstrap.api" not in dep_modules
        ):
            unguarded.append(f"{sorted(route.methods)} {route.path}")
    assert checked > 50, f"Expected full route audit, only checked {checked} routes"
    assert unguarded == [], f"Found business routes without capability dependency: {unguarded}"


# ---------------------------------------------------------------------------
# 4. Slice 2 Review Regressions (S2-02, S2-03, S2-05, S2-06)
# ---------------------------------------------------------------------------


def test_workspace_wide_revocation_reconciles_all_members_in_central(handoffs):
    """S2-02: Workspace-wide Revoke(all_devices=True, member_id=None) revokes all members."""
    service, tick, binding, owner, central, _ = handoffs
    op_id = binding.scope.operator_id
    editor_sub = "editor-sub-wide-99"
    editor_email = "editor-wide@example.invalid"

    with immediate_transaction(owner.engine) as conn:
        editor_id = _insert_member(
            conn,
            operator_id=op_id,
            issuer=binding.issuer,
            subject=editor_sub,
            email=editor_email,
            display_name="Ed Wide",
            role="editor",
            invited_by=op_id,
        )
    with immediate_transaction(service.engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.workspace_member_routing ("
                "routing_id, operator_id, invite_id, member_id, issuer, subject, email_key, "
                "role, status, expires_at, reservation_expires_at, claimed_at, updated_at, "
                "source_revision"
                ") VALUES ("
                ":rid, :op, NULL, :mid, :issuer, :sub, :ek, 'editor', 'active', "
                "NULL, NULL, :now, :now, 1)"
            ),
            {
                "rid": str(uuid4()),
                "op": op_id,
                "mid": editor_id,
                "issuer": binding.issuer,
                "sub": editor_sub,
                "ek": f"{binding.issuer}:{editor_email}",
                "now": tick[0],
            },
        )

    sign_in(handoffs)
    _sign_in_member(handoffs, subject=editor_sub, email=editor_email, member_id=editor_id)

    lifecycle = SourceLifecycle(
        owner.engine,
        mutation=owner.mutation,
        binding=owner.binding,
        clock=owner.clock,
    )
    authority = CentralSessionAuthority(central, service.provider)
    central.source.original_control.side_effect = lambda command: lifecycle.original(
        admin_actor(owner), command.reference()
    )

    with owner.engine.connect() as conn:
        rev = conn.execute(text("SELECT revision FROM main.access_meta WHERE id=1")).scalar_one()

    tick[0] += 1000
    intent = CommandIntent(
        deployment_id=binding.deployment_id,
        scope=binding.scope,
        kind="revoke",
        expected_revision=rev,
        access_epoch=binding.access_epoch,
        payload=Revoke(session_reference=None, all_devices=True, member_id=None),
    )
    cmd = SourceCommand(
        operation_id=str(uuid4()),
        idempotency_key="workspace-wide-revoke-" + str(uuid4()),
        intent=intent,
        request_hash=semantic_hash(intent),
    )
    lifecycle.execute(admin_actor(owner), cmd)
    authority.reconcile_revocation(binding, cmd)

    with service.engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT subject, revoked_at FROM main.managed_identity_sessions "
                    "WHERE operator_id=:op AND purpose='operator'"
                ),
                {"op": op_id},
            )
            .mappings()
            .all()
        )
    assert {r["subject"] for r in rows} == {binding.subject, editor_sub}
    assert all(r["revoked_at"] is not None for r in rows)


def test_commit_guard_preserves_insufficient_role_error_from_leases_verify():
    """S2-03: leases.verify() raising InsufficientRoleError must not convert to 401."""
    scope = WorkspaceScope(operator_id=str(uuid4()), workspace_id=str(uuid4()))
    session = MagicMock(session_id=str(uuid4()), access_epoch=1)
    member = AuthorizedMember(
        member_id=str(uuid4()),
        role="editor",
        display_name="Ed",
        session_generation=1,
        subject="sub-ed",
    )
    context = _AdmittedSession(
        identity=scope,
        restore=1,
        session=session,
        member=member,
        write=True,
    )
    leases = MagicMock()
    leases.current_recovery.get.return_value = None
    leases.verify.side_effect = InsufficientRoleError()

    with required_capabilities_scope():
        with pytest.raises(InsufficientRoleError):
            _verify_commit_session(
                leases,
                MagicMock(),
                lambda: (session, 1, scope, member),
                str(uuid4()),
                context,
            )


def test_conflict_attribution_covers_maintenance_finance_inspection_lease_intake(tmp_path: Path):
    """S2-05: /api/maintenance-issues/ and all 19 added domain conflict routes resolve."""
    sample_id = str(uuid4())
    assert infer_conflict_entity(f"/api/maintenance/issues/{sample_id}") == (None, None)

    expected_routes = [
        (f"/api/maintenance-issues/{sample_id}", "maintenance_issue"),
        (f"/api/maintenance-appointments/{sample_id}/cancel", "maintenance_appointment"),
        (f"/api/maintenance-quotes/{sample_id}", "maintenance_quote"),
        (f"/api/maintenance-assignments/{sample_id}", "maintenance_assignment"),
        (f"/api/maintenance-cost-contexts/{sample_id}", "maintenance_cost_context"),
        (f"/api/maintenance-expense-links/{sample_id}", "maintenance_expense_link"),
        (f"/api/rent-expectations/{sample_id}", "rent_expectation"),
        (f"/api/rent-receipts/{sample_id}", "rent_receipt"),
        (f"/api/prepaid-checks/{sample_id}", "prepaid_check"),
        (f"/api/late-fee-assessments/{sample_id}", "late_fee_assessment"),
        (f"/api/late-fee-receipts/{sample_id}", "late_fee_receipt"),
        (f"/api/expense-refunds/{sample_id}", "expense_refund"),
        (f"/api/security-deposit-settlements/{sample_id}", "security_deposit_settlement"),
        (f"/api/security-deposit-receipts/{sample_id}", "security_deposit_receipt"),
        (f"/api/security-deposit-deductions/{sample_id}", "security_deposit_deduction"),
        (f"/api/security-deposit-credits/{sample_id}", "security_deposit_credit"),
        (f"/api/security-deposit-refunds/{sample_id}", "security_deposit_refund"),
        (f"/api/condition-checklist-templates/{sample_id}", "condition_checklist_template"),
        (f"/api/termination-cases/{sample_id}", "lease_termination_case"),
        (f"/api/intake/sources/{sample_id}", "intake_source"),
    ]
    for path, entity_type in expected_routes:
        assert infer_conflict_entity(path) == (entity_type, sample_id), path

    # Verify live DB lookup on /api/maintenance-issues/{id}
    ws_root = tmp_path / "conflict_ws"
    ws_svc = WorkspaceService(
        LocalConfig(config_path=tmp_path / "conflict.json", workspace_path=ws_root),
        application_directory=APP_DIR,
    )
    ws_svc.initialize(in_place=True)
    member_id = str(uuid4())
    biz_engine = create_sqlite_engine(ws_svc.paths.database)
    try:
        _seed_profile(
            biz_engine, member_id=member_id, display_name="Maya Maint", status_label="active"
        )
        with immediate_transaction(biz_engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO audit_events ("
                    "id, occurred_at, entity_type, entity_id, action, before_snapshot, "
                    "after_snapshot, changed_fields, reason, actor_kind, actor_reference, "
                    "correlation_id, schema_version"
                    ") VALUES ("
                    ":id, '2026-12-29T12:00:00+00:00', 'maintenance_issue', :eid, 'updated', "
                    "'{}', '{}', '[]', NULL, 'hosted_operator', :actor, :cid, 1)"
                ),
                {"id": str(uuid4()), "eid": sample_id, "actor": member_id, "cid": str(uuid4())},
            )
    finally:
        biz_engine.dispose()

    with conflict_database_scope(
        ws_svc.paths.database, request_path=f"/api/maintenance-issues/{sample_id}"
    ):
        attribution = resolve_conflict_attribution()
    assert attribution == {
        "lastUpdatedByDisplayName": "Maya Maint",
        "lastUpdatedAt": "2026-12-29T12:00:00+00:00",
    }


def test_coverage_router_enforces_coverage_write_capability(tmp_path: Path):
    """S2-06: coverage_router write endpoints require 'coverage.write', not 'portfolio.write'."""
    from fastapi import Request

    ws_root = tmp_path / "cov_ws"
    cfg_path = tmp_path / "cov.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    ws_svc = WorkspaceService(
        LocalConfig(config_path=cfg_path, workspace_path=ws_root),
        application_directory=APP_DIR,
    )
    ws_svc.initialize(in_place=True)
    web_dir = tmp_path / "web_cov"
    web_dir.mkdir()
    (web_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(cfg_path, web_build_path=web_dir)

    write_routes = [
        route
        for route in _iter_api_routes(app)
        if route.path.startswith("/api/operator/coverage")
        and bool(route.methods - {"GET", "HEAD", "OPTIONS"})
    ]
    assert write_routes, "Expected at least one write route under /api/operator/coverage"

    dep_call = next(
        dep.call
        for dep in write_routes[0].dependant.dependencies
        if getattr(dep.call, "__module__", "") == "app.platform.actor_context"
    )
    req = Request({"type": "http", "method": "POST", "path": write_routes[0].path, "headers": []})
    actor_without_coverage_write = OperatorActor(
        reference=str(uuid4()),
        workspace_id=str(uuid4()),
        role="editor",
        capabilities=frozenset({"portfolio.read", "portfolio.write"}),
    )
    with operator_actor_scope(actor_without_coverage_write), required_capabilities_scope():
        with pytest.raises(InsufficientCapabilityError) as exc_info:
            dep_call(req)
    assert exc_info.value.capability == "coverage.write"
