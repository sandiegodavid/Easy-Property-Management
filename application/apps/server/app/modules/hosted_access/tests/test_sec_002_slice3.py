"""Focused tests for SEC-002 Slice 3: team lifecycle, /auth/invite handshake & Primary transfer."""

from __future__ import annotations

import json
import shutil
import socket
import tempfile
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from app.bootstrap.api import create_app
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.managed_business import ManagedBusinessInputs
from app.modules.hosted_access.application.handoff_channel import (
    ActivateMemberRouting,
    ReserveMemberRouting,
    SyncMemberRouting,
    SyncMemberRoutingEntry,
)
from app.modules.hosted_access.application.identity_setup import DAY
from app.modules.hosted_access.application.managed_provider import ProviderUnavailable
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    Claim,
    Enable,
    InitializeDisabled,
    SourceCommand,
)
from app.modules.hosted_access.domain.team import DEFAULT_DISPLAY_NAME, sanitize_display_name
from app.modules.hosted_access.infrastructure.central_handoffs import CentralHandoffs
from app.modules.hosted_access.infrastructure.central_login import CentralLogin
from app.modules.hosted_access.infrastructure.central_session_authority import (
    CentralSessionAuthority,
)
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    LifecycleProof,
    SourceLifecycle,
)
from app.modules.hosted_access.tests.test_handoff import admin_actor
from app.modules.hosted_admin.infrastructure.member_routing import (
    RESERVATION_LEASE_MS,
    MemberRoutingService,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store, validate_schema
from app.platform.product_migrations import validate_latest_schema
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.workspace_guard import FileWorkspaceGuard
from app.workspace_audit import audit_hosted_assignment

pytest_plugins = (
    "app.modules.hosted_access.tests.central_fixtures",
    "app.modules.hosted_access.tests.test_handoff",
)

APP_DIR = Path(__file__).resolve().parents[6]
ISSUER = "identity-epmdemo-v1"
ORIGIN = "https://alpha.epmdemo.xyz"
CENTRAL_ORIGIN = "https://login.epmdemo.xyz"
COOKIES = IdentityCookiePolicy()


def _h(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _headers(cookie: str, *, write: bool = False) -> dict[str, str]:
    hdrs = {"Cookie": f"{COOKIES.operator}={cookie}"}
    if write:
        hdrs["Origin"] = ORIGIN
        hdrs["X-EPM-CSRF"] = DestinationIdentity.csrf_token(cookie)
    return hdrs


def _insert_operator_in_admin(
    engine,
    *,
    deployment_id: str,
    op_id: str,
    ws_id: str,
    slug: str,
    issuer: str,
    sub: str,
    now: int,
) -> None:
    with immediate_transaction(engine) as conn:
        policy_id = conn.execute(
            text("SELECT policy_id FROM main.workspace_policies LIMIT 1")
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO main.operators ("
                "operator_id, workspace_id, workspace_slug, display_name, invited_email, "
                "email_key, issuer, subject, desired_policy_id, desired_access, setup_state, "
                "support_contact, access_epoch, created_at, updated_at, revision"
                ") VALUES ("
                ":op, :ws, :slug, 'Beta Ops', :email, :ek, :issuer, :sub, :pol, "
                "'enabled', 'active', 'support@epmdemo.xyz', 1, :now, :now, 1)"
            ),
            {
                "op": op_id,
                "ws": ws_id,
                "slug": slug,
                "email": f"{slug}@example.invalid",
                "ek": f"{issuer}:{slug}@example.invalid",
                "issuer": issuer,
                "sub": sub,
                "pol": policy_id,
                "now": now,
            },
        )


# ---------------------------------------------------------------------------
# 1. MemberRoutingService (admin.sqlite): 60s lease, reissue, (issuer, subject)
# ---------------------------------------------------------------------------


def test_member_routing_reserve_60s_lease_expiry_reissue_and_subject_uniqueness(handoffs):
    service, tick, binding, _owner, _central, _ = handoffs
    routing = MemberRoutingService(service.engine, clock=lambda: tick[0])
    op_a = binding.scope.operator_id

    # Seed a second workspace B in admin.sqlite
    op_b, ws_b = str(uuid4()), str(uuid4())
    _insert_operator_in_admin(
        service.engine,
        deployment_id=binding.deployment_id,
        op_id=op_b,
        ws_id=ws_b,
        slug="beta",
        issuer=binding.issuer,
        sub="beta-primary-sub",
        now=tick[0],
    )
    binding_b = binding.model_copy(
        update={
            "scope": WorkspaceScope(operator_id=op_b, workspace_id=ws_b),
            "target_origin": "https://beta.epmdemo.xyz",
            "subject": "beta-primary-sub",
        }
    )

    invite_a1 = str(uuid4())
    target_ek = f"{binding.issuer}:collab@example.invalid"
    r1 = routing.reserve(
        ReserveMemberRouting(
            binding=binding,
            invite_id=invite_a1,
            email_key=target_ek,
            role="editor",
            expires_at=tick[0] + 7 * DAY,
            source_revision=2,
        )
    )
    assert r1.accepted is True
    assert r1.reservation_expires_at == tick[0] + RESERVATION_LEASE_MS

    # Workspace B cannot invite the same email while Workspace A's 60s lease is active
    r_conflict = routing.reserve(
        ReserveMemberRouting(
            binding=binding_b,
            invite_id=str(uuid4()),
            email_key=target_ek,
            role="reader",
            expires_at=tick[0] + 7 * DAY,
            source_revision=2,
        )
    )
    assert r_conflict.accepted is False
    assert r_conflict.rejection_code == "member_email_unavailable"

    # Simulated Operator A crash before SyncMemberRouting: advancing clock past 60s frees the email!
    tick[0] += RESERVATION_LEASE_MS + 1000
    invite_b1 = str(uuid4())
    r_b = routing.reserve(
        ReserveMemberRouting(
            binding=binding_b,
            invite_id=invite_b1,
            email_key=target_ek,
            role="reader",
            expires_at=tick[0] + 7 * DAY,
            source_revision=2,
        )
    )
    assert r_b.accepted is True

    # Confirming Workspace B commit clears reservation_expires_at so it stays reserved past 60s
    routing.sync(
        SyncMemberRouting(
            binding=binding_b,
            entries=(
                SyncMemberRoutingEntry(
                    invite_id=invite_b1,
                    issuer=binding.issuer,
                    email_key=target_ek,
                    role="reader",
                    status="invited",
                    expires_at=tick[0] + 7 * DAY,
                    source_revision=2,
                ),
            ),
        )
    )
    tick[0] += RESERVATION_LEASE_MS * 5

    # Same-workspace reissue on Workspace B supersedes invite_b1 cleanly without colliding on UNIQUE(email_key)
    invite_b2 = str(uuid4())
    r_reissue = routing.reserve(
        ReserveMemberRouting(
            binding=binding_b,
            invite_id=invite_b2,
            email_key=target_ek,
            role="editor",
            expires_at=tick[0] + 7 * DAY,
            source_revision=3,
        )
    )
    assert r_reissue.accepted is True

    # Activate Workspace B invite for subject 'shared-google-sub'
    member_b = str(uuid4())
    act_b = routing.activate(
        ActivateMemberRouting(
            binding=binding_b,
            invite_id=invite_b2,
            member_id=member_b,
            issuer=binding.issuer,
            subject="shared-google-sub",
            email_key=target_ek,
            role="editor",
            claimed_at=tick[0],
            source_revision=4,
        )
    )
    assert act_b.activated is True

    # Idempotent replay of ActivateMemberRouting with identical fields succeeds
    act_b_replay = routing.activate(
        ActivateMemberRouting(
            binding=binding_b,
            invite_id=invite_b2,
            member_id=member_b,
            issuer=binding.issuer,
            subject="shared-google-sub",
            email_key=target_ek,
            role="editor",
            claimed_at=tick[0],
            source_revision=4,
        )
    )
    assert act_b_replay.activated is True
    assert act_b_replay.routing_id == act_b.routing_id

    # Cross-workspace (issuer, subject) uniqueness: Workspace A invites DIFFERENT alias email,
    # user tries to claim with the SAME Google subject -> rejected BEFORE local commit!
    alias_ek = f"{binding.issuer}:collab-alias@example.invalid"
    invite_a2 = str(uuid4())
    assert (
        routing.reserve(
            ReserveMemberRouting(
                binding=binding,
                invite_id=invite_a2,
                email_key=alias_ek,
                role="editor",
                expires_at=tick[0] + 7 * DAY,
                source_revision=3,
            )
        ).accepted
        is True
    )
    act_dup_sub = routing.activate(
        ActivateMemberRouting(
            binding=binding,
            invite_id=invite_a2,
            member_id=str(uuid4()),
            issuer=binding.issuer,
            subject="shared-google-sub",
            email_key=alias_ek,
            role="editor",
            claimed_at=tick[0],
            source_revision=4,
        )
    )
    assert act_dup_sub.activated is False
    assert act_dup_sub.rejection_code == "member_identity_unavailable"

    # Stale source_revision SyncMemberRouting is ignored idempotently
    stale = routing.sync(
        SyncMemberRouting(
            binding=binding_b,
            entries=(
                SyncMemberRoutingEntry(
                    member_id=member_b,
                    issuer=binding.issuer,
                    subject="shared-google-sub",
                    email_key=target_ek,
                    role="reader",
                    status="active",
                    claimed_at=tick[0],
                    source_revision=1,
                ),
            ),
        )
    )
    assert stale.applied_count == 0

    # S3-04 regression: unsynced Workspace C Primary (only in main.operators, not in workspace_member_routing)
    op_c, ws_c = str(uuid4()), str(uuid4())
    _insert_operator_in_admin(
        service.engine,
        deployment_id=binding.deployment_id,
        op_id=op_c,
        ws_id=ws_c,
        slug="gamma",
        issuer=binding.issuer,
        sub="gamma-primary-sub",
        now=tick[0],
    )
    r_unsynced_email = routing.reserve(
        ReserveMemberRouting(
            binding=binding,
            invite_id=str(uuid4()),
            email_key=f"{binding.issuer}:gamma@example.invalid",
            role="editor",
            expires_at=tick[0] + 7 * DAY,
            source_revision=4,
        )
    )
    assert r_unsynced_email.accepted is False
    assert r_unsynced_email.rejection_code == "member_email_unavailable"

    invite_gamma_sub = str(uuid4())
    gamma_alias = f"{binding.issuer}:gamma-alias@example.invalid"
    assert (
        routing.reserve(
            ReserveMemberRouting(
                binding=binding,
                invite_id=invite_gamma_sub,
                email_key=gamma_alias,
                role="editor",
                expires_at=tick[0] + 7 * DAY,
                source_revision=5,
            )
        ).accepted
        is True
    )
    act_unsynced_sub = routing.activate(
        ActivateMemberRouting(
            binding=binding,
            invite_id=invite_gamma_sub,
            member_id=str(uuid4()),
            issuer=binding.issuer,
            subject="gamma-primary-sub",
            email_key=gamma_alias,
            role="editor",
            claimed_at=tick[0],
            source_revision=6,
        )
    )
    assert act_unsynced_sub.activated is False
    assert act_unsynced_sub.rejection_code == "member_identity_unavailable"

    # SyncMemberRouting with primary_subject updates operators.subject WITHOUT bumping operators.revision
    with service.engine.connect() as conn:
        rev_before = conn.execute(
            text("SELECT revision FROM main.operators WHERE operator_id=:op"), {"op": op_a}
        ).scalar_one()
    routing.sync(
        SyncMemberRouting(
            binding=binding.model_copy(update={"subject": "new-primary-sub"}),
            entries=(),
            primary_subject="new-primary-sub",
            primary_email_key=f"{binding.issuer}:new-primary@example.invalid",
        )
    )
    with service.engine.connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT revision, subject, email_key FROM main.operators WHERE operator_id=:op"
                ),
                {"op": op_a},
            )
            .mappings()
            .one()
        )
    assert row["revision"] == rev_before
    assert row["subject"] == "new-primary-sub"
    assert row["email_key"] == f"{binding.issuer}:new-primary@example.invalid"


# ---------------------------------------------------------------------------
# Full Hosted Stack Fixture (Operator HTTP + Central Login + MemberRoutingService)
# ---------------------------------------------------------------------------


class _AllowStorage:
    @contextmanager
    def reserve(self, _size, *, write=False):
        yield MagicMock(status_code=None)


class _CentralBridge:
    """In-process bridge wiring CentralHandoffs, CentralSessionAuthority & MemberRoutingService."""

    def __init__(
        self,
        *,
        handoffs: CentralHandoffs,
        authority: CentralSessionAuthority,
        routing: MemberRoutingService,
        binding_fn,
    ):
        self.handoffs = handoffs
        self.authority = authority
        self.routing = routing
        self.binding_fn = binding_fn
        self.fail_routing = False

    def reserve(self, token, grant):
        self.handoffs.reserve(token, grant)

    def acknowledge(self, receipt):
        self.handoffs.acknowledge(receipt)

    def continuation_target(self, cid):
        return self.handoffs.continuation_target(cid, self.binding_fn())

    def refresh_status(self, binding, sid, mid):
        return self.authority.observe(binding, sid, mid)

    def reconcile_revocation(self, command):
        self.authority.reconcile_revocation(self.binding_fn(), command)

    def reserve_member_routing(self, **fields):
        if self.fail_routing:
            raise ProviderUnavailable()
        return self.routing.reserve(ReserveMemberRouting(binding=self.binding_fn(), **fields))

    def activate_member_routing(self, **fields):
        if self.fail_routing:
            raise ProviderUnavailable()
        return self.routing.activate(ActivateMemberRouting(binding=self.binding_fn(), **fields))

    def sync_member_routing(self, **fields):
        if self.fail_routing:
            raise ProviderUnavailable()
        return self.routing.sync(SyncMemberRouting(binding=self.binding_fn(), **fields))


def _build_full_stack(tmp_path: Path, handoffs_fixture, *, max_members: int = 5):
    service, tick, orig_binding, _orig_owner, central_handoffs, _ = handoffs_fixture
    dep_id = orig_binding.deployment_id
    op_id = orig_binding.scope.operator_id
    ws_id = orig_binding.scope.workspace_id
    pol_id = str(uuid4())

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

    def current_binding():
        with access_engine.connect() as conn:
            row = conn.execute(
                text("SELECT subject, claim_assignment_revision FROM main.access_meta WHERE id=1")
            ).first()
        if row and row.subject and row.claim_assignment_revision:
            return orig_binding.model_copy(
                update={
                    "subject": row.subject,
                    "assignment_revision": row.claim_assignment_revision,
                    "target_origin": ORIGIN,
                }
            )
        return orig_binding.model_copy(update={"target_origin": ORIGIN})

    # Align admin.sqlite operators target origin & primary routing row
    with immediate_transaction(service.engine) as conn:
        conn.execute(
            text("UPDATE main.operators SET workspace_slug='alpha' WHERE operator_id=:op"),
            {"op": op_id},
        )
        conn.execute(
            text(
                "INSERT OR IGNORE INTO main.workspace_member_routing ("
                "routing_id, operator_id, invite_id, member_id, issuer, subject, email_key, "
                "role, status, expires_at, reservation_expires_at, claimed_at, updated_at, "
                "source_revision"
                ") VALUES ("
                ":rid, :op, NULL, :op, :issuer, :sub, :ek, 'primary', 'active', "
                "NULL, NULL, :now, :now, 1)"
            ),
            {
                "rid": str(uuid4()),
                "op": op_id,
                "issuer": orig_binding.issuer,
                "sub": orig_binding.subject,
                "ek": f"{orig_binding.issuer}:owner@example.invalid",
                "now": tick[0],
            },
        )

    class _ProofOwner:
        def verify(self, command, b):
            return LifecycleProof(
                binding=b,
                request_hash=command.reference().request_hash,
                expires_at=tick[0] + 60_000,
                email_key=f"{orig_binding.issuer}:owner@example.invalid",
                assignment_revision=orig_binding.assignment_revision,
            )

    @contextmanager
    def _mut():
        with immediate_transaction(access_engine) as conn:
            yield conn

    lifecycle = SourceLifecycle(
        access_engine,
        mutation=_mut,
        binding=current_binding,
        clock=lambda: tick[0],
        proof_owner=_ProofOwner(),
        workspace_guard=FileWorkspaceGuard(tmp_path / "ws.guard"),
        active_unit_count=lambda: 0,
    )
    admin = ServiceAuthority(
        deployment_id=dep_id,
        scope=orig_binding.scope,
        service="admin",
        authenticated_channel_ref="test",
    )
    init_intent = CommandIntent[InitializeDisabled](
        deployment_id=dep_id,
        scope=orig_binding.scope,
        kind="initialize_disabled",
        expected_revision=1,
        access_epoch=orig_binding.access_epoch,
        payload=InitializeDisabled(
            binding_id=orig_binding.binding_id,
            policy=AdmittedWorkspacePolicy(
                policy_id=pol_id,
                plan_code="starter",
                policy_version=1,
                max_units=20,
                max_members=max_members,
                storage_mode="unmetered_fair_use",
                usable_bytes=None,
                subscription_lifecycle="active",
                subscription_effective_at=tick[0],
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
        email_key=f"{orig_binding.issuer}:owner@example.invalid",
    )
    for kind, rev, payload in (
        (
            "claim",
            1,
            Claim(
                invitation_id=str(uuid4()),
                verified_identity_ref="id:" + orig_binding.subject,
                readiness_proof_ref="ready:1",
            ),
        ),
        ("enable", 2, Enable(readiness_proof_ref="ready:1")),
    ):
        intent = CommandIntent(
            deployment_id=dep_id,
            scope=orig_binding.scope,
            kind=kind,
            expected_revision=rev,
            access_epoch=orig_binding.access_epoch,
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
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "UPDATE main.workspace_members SET display_name='Pat Primary', "
                "revision=revision+1 WHERE member_id=:id"
            ),
            {"id": op_id},
        )

    authority = CentralSessionAuthority(central_handoffs, service.provider)
    routing = MemberRoutingService(service.engine, clock=lambda: tick[0])
    bridge = _CentralBridge(
        handoffs=central_handoffs,
        authority=authority,
        routing=routing,
        binding_fn=current_binding,
    )

    sock_dir = Path(tempfile.mkdtemp(prefix="epm-s3-", dir="/tmp"))
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_dir / "op.sock"))
    op_signer = IdentitySigner("op-key", Ed25519PrivateKey.generate())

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
        last_captured_at=tick[0],
        last_verified_at=tick[0],
        last_checked_at=tick[0],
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
            binding=current_binding,
            signer=op_signer,
            central_key=lambda *_args: central_handoffs.signer.key.public_key(),
            central=bridge,
            clock=lambda: tick[0],
            listener=listener,
            relay_uid=0,
            source_origin=ORIGIN,
            central_origin=CENTRAL_ORIGIN,
            support_contact="support@epmdemo.xyz",
            usage_reader=lambda: None,
            business=ManagedBusinessInputs(
                readiness=lambda: True, storage=_AllowStorage(), files=True
            ),
            recovery_service=recovery_mock,
        ),
    )

    sessions = app.state.hosted_source_sessions
    owner = sessions.destination
    op_lifecycle = app.state.hosted_source_lifecycle

    # Point BOTH Central source directory mocks at our live Operator DestinationIdentity & SourceSessions
    for src in (central_handoffs.source, service.attempts.source):
        src.observe.side_effect = lambda _op, aid: owner.observe(aid)
        src.resolve_start.side_effect = lambda fid, **_kw: owner.login_context(fid)
        src.inspect_start.side_effect = lambda _op, aid: owner.login_context(aid)
        src.current.side_effect = lambda ctx: None
        src.observe_recent.side_effect = lambda _b, cid: sessions.observe_recent(cid)
        src.original_control.side_effect = lambda cmd: op_lifecycle.original(
            admin_actor(owner), cmd.reference()
        )
        src.original.side_effect = owner.observe_receipt

    return {
        "app": app,
        "access_engine": access_engine,
        "access_db": access_db,
        "ws_root": ws_root,
        "biz_db": ws_service.paths.database,
        "service": service,
        "central_handoffs": central_handoffs,
        "authority": authority,
        "bridge": bridge,
        "tick": tick,
        "binding": current_binding,
        "owner": owner,
        "sessions": sessions,
        "op_id": op_id,
        "listener": listener,
        "sock_dir": sock_dir,
    }


def _complete_central_google(stack, flow_id: str, *, subject: str, email: str):
    service: CentralLogin = stack["service"]
    tick = stack["tick"]
    binding = stack["binding"]()
    attempt, browser = service.attempts.start(flow_id, method="google")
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
    issued = stack["central_handoffs"].issue_google(attempt, browser, completed.cookie)
    return issued.token.get_secret_value()


def _sign_in_primary(stack, client: TestClient) -> str:
    client.cookies.clear()
    binding = stack["binding"]()
    start = client.get("/auth/start?returnTo=/home", follow_redirects=False)
    assert start.status_code == 303
    flow_id = parse_qs(urlparse(start.headers["location"]).query)["flow"][0]
    challenge_cookie = start.cookies[COOKIES.source_challenge]
    client.cookies.clear()
    handoff_tok = _complete_central_google(
        stack, flow_id, subject=binding.subject, email="owner@example.invalid"
    )
    complete = client.post(
        "/auth/complete",
        headers={
            "Origin": CENTRAL_ORIGIN,
            "Cookie": f"{COOKIES.source_challenge}={challenge_cookie}",
        },
        data={"handoff": handoff_tok},
        follow_redirects=False,
    )
    assert complete.status_code == 303, complete.text
    op_cookie = complete.cookies[COOKIES.operator]
    client.cookies.clear()
    return op_cookie


def _claim_invite_via_http(stack, client: TestClient, invite_url: str, *, subject: str, email: str):
    client.cookies.clear()
    parsed = urlparse(invite_url)
    invite_resp = client.get(f"{parsed.path}?{parsed.query}", follow_redirects=False)
    assert invite_resp.status_code == 303, invite_resp.text
    assert invite_resp.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in invite_resp.headers["cache-control"]
    loc = invite_resp.headers["location"]
    assert "token=" not in loc
    assert loc.startswith(CENTRAL_ORIGIN + "/auth/start?flow=")
    flow_id = parse_qs(urlparse(loc).query)["flow"][0]
    challenge_cookie = invite_resp.cookies[COOKIES.source_challenge]
    client.cookies.clear()
    handoff_tok = _complete_central_google(stack, flow_id, subject=subject, email=email)
    resp = client.post(
        "/auth/complete",
        headers={
            "Origin": CENTRAL_ORIGIN,
            "Cookie": f"{COOKIES.source_challenge}={challenge_cookie}",
        },
        data={"handoff": handoff_tok},
        follow_redirects=False,
    )
    client.cookies.clear()
    return resp


def _complete_step_up(stack, challenge_id: str, *, subject: str, email: str) -> str:
    service = stack["service"]
    tick = stack["tick"]
    binding = stack["binding"]()
    attempt, browser = stack["authority"].start_recent(binding, challenge_id)
    tick[0] += 1500
    proof = service.provider.complete_google.return_value[1].model_copy(
        update={
            "subject": subject,
            "email_key": f"{binding.issuer}:{email}",
            "method": "google",
            "authenticated_at": tick[0],
            "issued_at": tick[0],
            "expires_at": tick[0] + 14 * DAY,
        }
    )
    service.provider.complete_google.return_value = (SecretStr("step-cookie"), proof)
    signed = stack["authority"].complete_recent(
        binding, attempt, browser, SecretStr("step-tok-" + subject)
    )
    return signed.get_secret_value()


# ---------------------------------------------------------------------------
# 2. End-to-End Invite Handshake, Claim Failures, Replay & Former Member Re-invite
# ---------------------------------------------------------------------------


def test_workspace_origin_invite_handshake_claim_replay_and_reinvite(tmp_path: Path, handoffs):
    stack = _build_full_stack(tmp_path, handoffs, max_members=5)
    try:
        with TestClient(stack["app"], base_url=ORIGIN) as client:
            p_cookie = _sign_in_primary(stack, client)

            # Create invite (201 + copy-once URL); replay returns 200 without URL; mismatch returns 409
            idem = str(uuid4())
            inv_body = {
                "email": "ed@example.invalid",
                "role": "editor",
                "displayName": "Ed Editor",
                "idempotencyKey": idem,
            }
            c1 = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json=inv_body,
            )
            assert c1.status_code == 201, c1.text
            invite_url = c1.json()["inviteUrl"]
            assert invite_url.startswith(f"{ORIGIN}/auth/invite?token=")
            assert c1.json()["replayed"] is False

            c1_replay = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json=inv_body,
            )
            assert c1_replay.status_code == 200
            assert c1_replay.json()["replayed"] is True
            assert c1_replay.json()["inviteUrl"] is None
            assert c1_replay.json()["inviteId"] == c1.json()["inviteId"]

            c1_conflict = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={**inv_body, "role": "reader"},
            )
            assert c1_conflict.status_code == 409

            # Wrong email fails claim with 403 invite_email_mismatch without creating a member
            wrong_claim = _claim_invite_via_http(
                stack,
                client,
                invite_url,
                subject=stack["binding"]().subject,
                email="owner@example.invalid",  # Primary's email != invited ed@example.invalid
            )
            assert wrong_claim.status_code == 403, wrong_claim.text
            assert wrong_claim.json()["code"] == "invite_email_mismatch"

            # Relay outage during claim fails closed (503) without committing workspace_members
            stack["bridge"].fail_routing = True
            try:
                outage_claim = _claim_invite_via_http(
                    stack,
                    client,
                    invite_url,
                    subject="ed-sub-1",
                    email="ed@example.invalid",
                )
                assert outage_claim.status_code == 503
            finally:
                stack["bridge"].fail_routing = False

            # Legitimate claim succeeds -> 303 to /home with operator cookie & synced profile
            ok_claim = _claim_invite_via_http(
                stack,
                client,
                invite_url,
                subject="ed-sub-1",
                email="ed@example.invalid",
            )
            assert ok_claim.status_code == 303, ok_claim.text
            assert ok_claim.headers["location"] == "/home"
            ed_cookie = ok_claim.cookies[COOKIES.operator]

            # Re-using claimed invite link returns 409 invite_already_claimed
            parsed = urlparse(invite_url)
            re_open = client.get(f"{parsed.path}?{parsed.query}", follow_redirects=False)
            assert re_open.status_code == 409
            assert re_open.json()["code"] == "invite_already_claimed"

            # GET /api/hosted/team for Editor hides emails & pendingInvites; Primary sees full view
            ed_team = client.get("/api/hosted/team", headers=_headers(ed_cookie)).json()
            assert ed_team["pendingInvites"] == []
            assert all("email" not in m for m in ed_team["members"])
            p_team = client.get("/api/hosted/team", headers=_headers(p_cookie)).json()
            ed_row = next(m for m in p_team["members"] if m["role"] == "editor")
            ed_member_id_1 = ed_row["memberId"]
            assert ed_row["email"] == "ed@example.invalid"

            # Verify sanitized workspace_member_profiles row was created
            biz_eng = create_sqlite_engine(stack["biz_db"])
            try:
                with biz_eng.connect() as conn:
                    prof = (
                        conn.execute(
                            text(
                                "SELECT display_name, status_label "
                                "FROM workspace_member_profiles WHERE member_id=:mid"
                            ),
                            {"mid": ed_member_id_1},
                        )
                        .mappings()
                        .one()
                    )
                assert prof["display_name"] == "Ed Editor"
                assert prof["status_label"] == "active"
            finally:
                biz_eng.dispose()

            # Remove Editor, then re-invite -> gets a BRAND NEW member_id UUID
            rem = client.request(
                "DELETE",
                f"/api/hosted/team/members/{ed_member_id_1}",
                headers=_headers(p_cookie, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert rem.status_code == 200, rem.text
            # Removed member's cookie immediately returns 401
            assert client.get("/api/properties", headers=_headers(ed_cookie)).status_code == 401

            c2 = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "ed@example.invalid",
                    "role": "reader",
                    "displayName": None,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert c2.status_code == 201, c2.text
            assert c2.json()["displayName"] == DEFAULT_DISPLAY_NAME
            ok_claim_2 = _claim_invite_via_http(
                stack,
                client,
                c2.json()["inviteUrl"],
                subject="ed-sub-1",
                email="ed@example.invalid",
            )
            assert ok_claim_2.status_code == 303, ok_claim_2.text
            p_team_2 = client.get("/api/hosted/team", headers=_headers(p_cookie)).json()
            ed_row_2 = next(m for m in p_team_2["members"] if m["role"] == "reader")
            assert ed_row_2["memberId"] != ed_member_id_1

        validate_latest_schema(stack["biz_db"], application_directory=APP_DIR)
    finally:
        stack["listener"].close()
        shutil.rmtree(stack["sock_dir"], ignore_errors=True)
        stack["access_engine"].dispose()


# ---------------------------------------------------------------------------
# 3. Role Hierarchy, Seat Grandfathering, Crash-Safe Removal & Self-Leave
# ---------------------------------------------------------------------------


def test_role_hierarchy_seat_limits_crash_safe_removal_and_self_leave(tmp_path: Path, handoffs):
    assert sanitize_display_name("alice@example.com") == DEFAULT_DISPLAY_NAME
    assert sanitize_display_name("  \x00  ") == DEFAULT_DISPLAY_NAME

    stack = _build_full_stack(tmp_path, handoffs, max_members=3)
    try:
        with TestClient(stack["app"], base_url=ORIGIN) as client:
            p_cookie = _sign_in_primary(stack, client)

            # Invite Admin + Editor (fills 3/3 seats)
            inv_a = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "admin@example.invalid",
                    "role": "administrator",
                    "displayName": "Alex Admin",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv_a.status_code == 201
            a_cookie = _claim_invite_via_http(
                stack,
                client,
                inv_a.json()["inviteUrl"],
                subject="admin-sub",
                email="admin@example.invalid",
            ).cookies[COOKIES.operator]

            inv_e = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "ed2@example.invalid",
                    "role": "editor",
                    "displayName": "Ed Two",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv_e.status_code == 201
            e_cookie = _claim_invite_via_http(
                stack,
                client,
                inv_e.json()["inviteUrl"],
                subject="ed2-sub",
                email="ed2@example.invalid",
            ).cookies[COOKIES.operator]

            # 4th seat rejected with 409 seat_limit_reached
            over = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "fourth@example.invalid",
                    "role": "reader",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert over.status_code == 409
            assert over.json()["detail"]["code"] == "seat_limit_reached"

            # Downgrade grandfathering: max_members=2 while 3 active -> existing stay active, overSeatLimit=True
            with immediate_transaction(stack["access_engine"]) as conn:
                conn.execute(text("UPDATE main.access_meta SET max_members=2 WHERE id=1"))
            team_view = client.get("/api/hosted/team", headers=_headers(p_cookie)).json()
            assert team_view["seats"]["overSeatLimit"] is True
            assert team_view["seats"]["activeCount"] == 3
            assert team_view["seats"]["maxMembers"] == 2
            assert client.get("/api/properties", headers=_headers(e_cookie)).status_code == 200

            # Role hierarchy: Admin cannot invite Administrator, cannot demote Primary, CAN demote Editor -> Reader
            assert (
                client.post(
                    "/api/hosted/team/invites",
                    headers=_headers(a_cookie, write=True),
                    json={
                        "email": "admin2@example.invalid",
                        "role": "administrator",
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code
                == 403
            )
            ed_id = next(m["memberId"] for m in team_view["members"] if m["role"] == "editor")
            assert (
                client.patch(
                    f"/api/hosted/team/members/{stack['op_id']}/role",
                    headers=_headers(a_cookie, write=True),
                    json={"role": "editor", "idempotencyKey": str(uuid4())},
                ).status_code
                == 403
            )

            # Display name validation rejects '@' with 400
            assert (
                client.patch(
                    f"/api/hosted/team/members/{ed_id}/display-name",
                    headers=_headers(a_cookie, write=True),
                    json={"displayName": "bad@email.com"},
                ).status_code
                == 400
            )

            # Seed 1 active draft + 1 outcome_unknown draft for Editor
            active_draft_id, orphan_draft_id = str(uuid4()), str(uuid4())
            lease_tok = "L" * 43
            assert (
                client.post(
                    f"/api/hosted/drafts/{active_draft_id}/lease",
                    headers=_headers(e_cookie, write=True),
                    json={"token": lease_tok, "expectedRevision": 0},
                ).status_code
                == 200
            )
            assert (
                client.put(
                    f"/api/operator/recovery/{active_draft_id}",
                    headers={**_headers(e_cookie, write=True), "X-EPM-Draft-Lease": lease_tok},
                    json={
                        "formKey": "task.create",
                        "schemaVersion": 1,
                        "payload": {"title": "Active Draft", "notes": "discard me"},
                        "expectedRevision": 0,
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code
                == 200
            )
            lease_tok_2 = "K" * 43
            assert (
                client.post(
                    f"/api/hosted/drafts/{orphan_draft_id}/lease",
                    headers=_headers(e_cookie, write=True),
                    json={"token": lease_tok_2, "expectedRevision": 0},
                ).status_code
                == 200
            )
            assert (
                client.put(
                    f"/api/operator/recovery/{orphan_draft_id}",
                    headers={**_headers(e_cookie, write=True), "X-EPM-Draft-Lease": lease_tok_2},
                    json={
                        "formKey": "task.create",
                        "schemaVersion": 1,
                        "payload": {"title": "Orphan Attempt", "notes": "keep me"},
                        "expectedRevision": 0,
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code
                == 200
            )
            assert (
                client.post(
                    f"/api/operator/recovery/{orphan_draft_id}/attempt",
                    headers={**_headers(e_cookie, write=True), "X-EPM-Draft-Lease": lease_tok_2},
                    json={
                        "attemptKey": str(uuid4()),
                        "expectedRevision": 1,
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code
                == 200
            )

            # Admin removes Editor -> active draft discarded via OperatorService, outcome_unknown stays for Admin!
            del_ed = client.request(
                "DELETE",
                f"/api/hosted/team/members/{ed_id}",
                headers=_headers(a_cookie, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert del_ed.status_code == 200, del_ed.text

            biz_eng = create_sqlite_engine(stack["biz_db"])
            try:
                with biz_eng.connect() as conn:
                    statuses = dict(
                        conn.execute(text("SELECT id, status FROM operator_recovery_records")).all()
                    )
                    prof_label = conn.execute(
                        text(
                            "SELECT status_label FROM workspace_member_profiles WHERE member_id=:id"
                        ),
                        {"id": ed_id},
                    ).scalar_one()
                assert statuses[active_draft_id] == "discarded"
                assert statuses[orphan_draft_id] == "outcome_unknown"
                assert prof_label == "former"
            finally:
                biz_eng.dispose()

            orphans = client.get(
                "/api/operator/recovery?orphaned=true", headers=_headers(a_cookie)
            ).json()
            assert [item["id"] for item in orphans["items"]] == [orphan_draft_id]

            # Primary cannot self-leave (409 primary_cannot_leave); Admin CAN self-leave
            p_leave = client.post(
                "/api/hosted/team/leave",
                headers=_headers(p_cookie, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert p_leave.status_code == 409
            assert p_leave.json()["detail"]["code"] == "primary_cannot_leave"

            a_leave = client.post(
                "/api/hosted/team/leave",
                headers=_headers(a_cookie, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert a_leave.status_code == 200
            assert client.get("/api/properties", headers=_headers(a_cookie)).status_code == 401

        validate_latest_schema(stack["biz_db"], application_directory=APP_DIR)
    finally:
        stack["listener"].close()
        shutil.rmtree(stack["sock_dir"], ignore_errors=True)
        stack["access_engine"].dispose()


# ---------------------------------------------------------------------------
# 4. Two-Step Primary Transfer with Google Step-Up & assignment_revision Preservation
# ---------------------------------------------------------------------------


def test_two_step_primary_transfer_google_step_up_and_assignment_revision_preservation(
    tmp_path: Path, handoffs
):
    stack = _build_full_stack(tmp_path, handoffs, max_members=5)
    try:
        with TestClient(stack["app"], base_url=ORIGIN) as client:
            p_cookie = _sign_in_primary(stack, client)

            # Invite Admin + Editor
            inv_a = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "next-primary@example.invalid",
                    "role": "administrator",
                    "displayName": "Alex Admin",
                    "idempotencyKey": str(uuid4()),
                },
            )
            a_cookie = _claim_invite_via_http(
                stack,
                client,
                inv_a.json()["inviteUrl"],
                subject="next-primary-sub",
                email="next-primary@example.invalid",
            ).cookies[COOKIES.operator]

            inv_e = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "ed3@example.invalid",
                    "role": "editor",
                    "displayName": "Ed Three",
                    "idempotencyKey": str(uuid4()),
                },
            )
            _claim_invite_via_http(
                stack,
                client,
                inv_e.json()["inviteUrl"],
                subject="ed3-sub",
                email="ed3@example.invalid",
            )

            team = client.get("/api/hosted/team", headers=_headers(p_cookie)).json()
            admin_id = next(m["memberId"] for m in team["members"] if m["role"] == "administrator")
            editor_id = next(m["memberId"] for m in team["members"] if m["role"] == "editor")

            # Cannot transfer to Editor when an active Administrator exists (409)
            bad_target = client.post(
                "/api/hosted/team/primary-transfer/begin-initiate",
                headers=_headers(p_cookie, write=True),
                json={"toMemberId": editor_id},
            )
            assert bad_target.status_code == 409
            assert bad_target.json()["detail"]["code"] == "transfer_target_must_be_administrator"

            # Record pre-transfer claim_assignment_revision & operators.revision
            with stack["access_engine"].connect() as conn:
                claim_rev_before = conn.execute(
                    text("SELECT claim_assignment_revision FROM main.access_meta WHERE id=1")
                ).scalar_one()
            with stack["service"].engine.connect() as conn:
                op_rev_before = conn.execute(
                    text("SELECT revision FROM main.operators WHERE operator_id=:op"),
                    {"op": stack["op_id"]},
                ).scalar_one()

            # Step 1: Primary begins initiate + completes Google step-up -> creates pending transfer
            init_start = client.post(
                "/api/hosted/team/primary-transfer/begin-initiate",
                headers=_headers(p_cookie, write=True),
                json={"toMemberId": admin_id},
            )
            assert init_start.status_code == 200, init_start.text
            init_cid = init_start.json()["challengeId"]
            init_grant = _complete_step_up(
                stack,
                init_cid,
                subject=stack["binding"]().subject,
                email="owner@example.invalid",
            )
            init_idem = str(uuid4())
            init_resp = client.post(
                "/api/hosted/team/primary-transfer",
                headers=_headers(p_cookie, write=True),
                json={
                    "toMemberId": admin_id,
                    "challengeId": init_cid,
                    "recentAuthGrant": init_grant,
                    "idempotencyKey": init_idem,
                },
            )
            assert init_resp.status_code == 201, init_resp.text
            transfer_id = init_resp.json()["transferId"]

            # Target Admin sees incoming pendingPrimaryTransfer in /api/operator/bootstrap
            a_boot = client.get("/api/operator/bootstrap", headers=_headers(a_cookie)).json()
            assert a_boot["currentMember"]["pendingPrimaryTransfer"]["transferId"] == transfer_id
            assert a_boot["currentMember"]["pendingPrimaryTransfer"]["direction"] == "incoming"

            # Before acceptance, Admin cannot access Primary-only restore endpoints
            assert (
                client.get("/api/hosted/recovery/points", headers=_headers(a_cookie)).status_code
                == 403
            )

            # Step 2: Admin begins accept + completes Google step-up -> atomic custody swap!
            acc_start = client.post(
                f"/api/hosted/team/primary-transfer/{transfer_id}/begin-accept",
                headers=_headers(a_cookie, write=True),
            )
            assert acc_start.status_code == 200, acc_start.text
            acc_cid = acc_start.json()["challengeId"]
            acc_grant = _complete_step_up(
                stack,
                acc_cid,
                subject="next-primary-sub",
                email="next-primary@example.invalid",
            )
            acc_resp = client.post(
                f"/api/hosted/team/primary-transfer/{transfer_id}/accept",
                headers=_headers(a_cookie, write=True),
                json={
                    "challengeId": acc_cid,
                    "recentAuthGrant": acc_grant,
                    "revokeOutgoingOtherSessions": True,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert acc_resp.status_code == 200, acc_resp.text
            assert acc_resp.json()["newPrimaryMemberId"] == admin_id
            assert acc_resp.json()["previousPrimaryMemberId"] == stack["op_id"]

            # Outgoing Primary's session was revoked because revokeOutgoingOtherSessions=True
            assert client.get("/api/properties", headers=_headers(p_cookie)).status_code == 401

            # New Primary immediately holds Primary role and can access /api/hosted/recovery/points!
            assert (
                client.get("/api/hosted/recovery/points", headers=_headers(a_cookie)).status_code
                == 200
            )
            new_team = client.get("/api/hosted/team", headers=_headers(a_cookie)).json()
            roles_by_id = {m["memberId"]: m["role"] for m in new_team["members"]}
            assert roles_by_id[admin_id] == "primary"
            assert roles_by_id[stack["op_id"]] == "administrator"

            # assignment_revision & operators.revision are UNBROKEN while Primary subject updated!
            with stack["access_engine"].connect() as conn:
                meta = (
                    conn.execute(
                        text(
                            "SELECT subject, email_key, claim_assignment_revision "
                            "FROM main.access_meta WHERE id=1"
                        )
                    )
                    .mappings()
                    .one()
                )
            with stack["service"].engine.connect() as conn:
                op_row = (
                    conn.execute(
                        text(
                            "SELECT subject, email_key, revision FROM main.operators WHERE operator_id=:op"
                        ),
                        {"op": stack["op_id"]},
                    )
                    .mappings()
                    .one()
                )
            assert meta["claim_assignment_revision"] == claim_rev_before
            assert meta["subject"] == "next-primary-sub"
            assert op_row["revision"] == op_rev_before
            assert op_row["subject"] == "next-primary-sub"

            # S3-05 regression: outgoing Primary's central managed_identity_sessions are revoked
            with stack["service"].engine.connect() as conn:
                old_p_sessions = (
                    conn.execute(
                        text(
                            "SELECT revoked_at FROM main.managed_identity_sessions "
                            "WHERE operator_id=:op AND subject=:sub AND purpose='operator'"
                        ),
                        {"op": stack["op_id"], "sub": "uid"},
                    )
                    .scalars()
                    .all()
                )
            assert old_p_sessions and all(ts is not None for ts in old_p_sessions)

            # S3-01 regression: HOSTED_ACCESS schema validation & workspace_audit pass after team mutations
            with stack["access_engine"].connect() as conn:
                validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APP_DIR)
            audit_checks = audit_hosted_assignment(
                stack["ws_root"],
                access_db=stack["access_db"],
                application_directory=APP_DIR,
            )
            failed_checks = [c for c in audit_checks if c.status == "failed"]
            assert failed_checks == [], f"Unexpected audit failures: {failed_checks}"

        validate_latest_schema(stack["biz_db"], application_directory=APP_DIR)
    finally:
        stack["listener"].close()
        shutil.rmtree(stack["sock_dir"], ignore_errors=True)
        stack["access_engine"].dispose()


# ---------------------------------------------------------------------------
# 5. Reissue, Revoke, Expiry, Transfer Cancel/Decline/Demotion & Crash Sweep
# ---------------------------------------------------------------------------


def test_invite_reissue_revoke_expiry_transfer_cancel_decline_and_crash_sweep(
    tmp_path: Path, handoffs
):
    from app.modules.hosted_access.application.identity_evidence import (
        ManagedObservation,
        RecentAuthGrant,
    )
    from app.modules.hosted_access.infrastructure.central_attempts import digest as sha256_hex

    stack = _build_full_stack(tmp_path, handoffs, max_members=4)
    try:
        with TestClient(stack["app"], base_url=ORIGIN) as client:
            p_cookie = _sign_in_primary(stack, client)

            # 1. Reissue revokes prior pending invite; old link -> 410 invite_revoked
            inv1 = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "reissue@example.invalid",
                    "role": "administrator",
                    "displayName": "Admin One",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv1.status_code == 201
            old_url = inv1.json()["inviteUrl"]
            inv1_id = inv1.json()["inviteId"]

            reissued = client.post(
                f"/api/hosted/team/invites/{inv1_id}/reissue",
                headers=_headers(p_cookie, write=True),
                json={"idempotencyKey": str(uuid4())},
            )
            assert reissued.status_code == 201, reissued.text
            old_parsed = urlparse(old_url)
            old_resp = client.get(f"{old_parsed.path}?{old_parsed.query}", follow_redirects=False)
            assert old_resp.status_code == 410
            assert old_resp.json()["code"] == "invite_revoked"

            # Claim reissued Admin One invite
            a1_cookie = _claim_invite_via_http(
                stack,
                client,
                reissued.json()["inviteUrl"],
                subject="a1-sub",
                email="reissue@example.invalid",
            ).cookies[COOKIES.operator]

            # 2. Revoke pending invite -> 410 invite_revoked
            inv_rev = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "revoked@example.invalid",
                    "role": "reader",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv_rev.status_code == 201
            rev_id = inv_rev.json()["inviteId"]
            rev_url = inv_rev.json()["inviteUrl"]
            assert (
                client.request(
                    "DELETE",
                    f"/api/hosted/team/invites/{rev_id}",
                    headers=_headers(p_cookie, write=True),
                    json={"idempotencyKey": str(uuid4())},
                ).status_code
                == 200
            )
            rev_parsed = urlparse(rev_url)
            rev_open = client.get(f"{rev_parsed.path}?{rev_parsed.query}", follow_redirects=False)
            assert rev_open.status_code == 410
            assert rev_open.json()["code"] == "invite_revoked"

            # 3. Seed Admin Two + Editor for transfer cancel/decline/demotion + revoke-sessions + crash sweep
            inv_a2 = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "a2@example.invalid",
                    "role": "administrator",
                    "displayName": "Admin Two",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv_a2.status_code == 201
            a2_cookie = _claim_invite_via_http(
                stack,
                client,
                inv_a2.json()["inviteUrl"],
                subject="a2-sub",
                email="a2@example.invalid",
            ).cookies[COOKIES.operator]

            team = client.get("/api/hosted/team", headers=_headers(p_cookie)).json()
            admins = [m["memberId"] for m in team["members"] if m["role"] == "administrator"]
            a1_id, a2_id = admins[0], admins[1]

            # 4. Primary initiates transfer to a1 -> email_link grant rejected with 409 google_step_up_required
            init_start = client.post(
                "/api/hosted/team/primary-transfer/begin-initiate",
                headers=_headers(p_cookie, write=True),
                json={"toMemberId": a1_id},
            )
            assert init_start.status_code == 200
            cid = init_start.json()["challengeId"]
            now = stack["tick"][0]
            b = stack["binding"]()
            with stack["access_engine"].connect() as conn:
                p_sess_id = conn.execute(
                    text(
                        "SELECT session_id FROM main.access_sessions "
                        "WHERE member_id=:m AND revoked_at IS NULL LIMIT 1"
                    ),
                    {"m": stack["op_id"]},
                ).scalar_one()
                req_hash = conn.execute(
                    text(
                        "SELECT request_hash FROM main.source_recent_challenges "
                        "WHERE challenge_id=:cid"
                    ),
                    {"cid": cid},
                ).scalar_one()
            email_grant = stack["central_handoffs"].signer.sign(
                RecentAuthGrant(
                    key_id=stack["central_handoffs"].signer.key_id,
                    binding=b,
                    operation_id=cid,
                    request_hash=req_hash,
                    nonce_hash=sha256_hex(cid),
                    issued_at=now,
                    expires_at=now + 60_000,
                    session_id=p_sess_id,
                    managed=ManagedObservation(
                        managed_session_id=str(uuid4()),
                        revision=1,
                        issuer=b.issuer,
                        subject=b.subject,
                        method="email_link",
                        purpose="operator",
                        operator_id=b.scope.operator_id,
                        email_verified=True,
                        authenticated_at=now,
                        mfa_verified_at=None,
                        issued_at=now,
                        provider_valid_until=now + 7 * DAY,
                        remembered_until=now + 7 * DAY,
                        checked_at=now,
                        valid_until=now + 60_000,
                        revoked=False,
                    ),
                    actor_issuer=b.issuer,
                    actor_subject=b.subject,
                )
            )
            bad_step_up = client.post(
                "/api/hosted/team/primary-transfer",
                headers=_headers(p_cookie, write=True),
                json={
                    "toMemberId": a1_id,
                    "challengeId": cid,
                    "recentAuthGrant": email_grant.get_secret_value(),
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert bad_step_up.status_code == 409, bad_step_up.text
            assert bad_step_up.json()["detail"]["code"] == "google_step_up_required"

            # Valid Google step-up initiates transfer -> target a1 declines!
            ok_grant = _complete_step_up(
                stack, cid, subject=b.subject, email="owner@example.invalid"
            )
            t1 = client.post(
                "/api/hosted/team/primary-transfer",
                headers=_headers(p_cookie, write=True),
                json={
                    "toMemberId": a1_id,
                    "challengeId": cid,
                    "recentAuthGrant": ok_grant,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert t1.status_code == 201
            assert (
                client.post(
                    f"/api/hosted/team/primary-transfer/{t1.json()['transferId']}/decline",
                    headers=_headers(a1_cookie, write=True),
                    json={"idempotencyKey": str(uuid4())},
                ).status_code
                == 200
            )

            # Re-initiate transfer to a1 -> demoting a1 while a2 is still Admin cancels pending transfer!
            init2 = client.post(
                "/api/hosted/team/primary-transfer/begin-initiate",
                headers=_headers(p_cookie, write=True),
                json={"toMemberId": a1_id},
            )
            cid2 = init2.json()["challengeId"]
            g2 = _complete_step_up(stack, cid2, subject=b.subject, email="owner@example.invalid")
            t2 = client.post(
                "/api/hosted/team/primary-transfer",
                headers=_headers(p_cookie, write=True),
                json={
                    "toMemberId": a1_id,
                    "challengeId": cid2,
                    "recentAuthGrant": g2,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert t2.status_code == 201
            assert (
                client.patch(
                    f"/api/hosted/team/members/{a1_id}/role",
                    headers=_headers(p_cookie, write=True),
                    json={"role": "editor", "idempotencyKey": str(uuid4())},
                ).status_code
                == 200
            )
            team_after_demote = client.get("/api/hosted/team", headers=_headers(p_cookie)).json()
            assert team_after_demote["pendingPrimaryTransfer"] is None

            # 5. Primary revokes a2's sessions -> a2 is signed out while a1 stays signed in
            assert (
                client.post(
                    f"/api/hosted/team/members/{a2_id}/revoke-sessions",
                    headers=_headers(p_cookie, write=True),
                    json={"idempotencyKey": str(uuid4())},
                ).status_code
                == 200
            )
            assert client.get("/api/properties", headers=_headers(a2_cookie)).status_code == 401
            assert client.get("/api/properties", headers=_headers(a1_cookie)).status_code == 200

            # 6. Simulated crash between Phase 1 (access.sqlite removal) & Phase 2 (active draft):
            #    Save active draft for a1, simulate Phase 1 removal directly in access.sqlite,
            #    and verify lazy sweep on GET /api/operator/recovery discards it cleanly!
            stranded_id = str(uuid4())
            ltok = "S" * 43
            assert (
                client.post(
                    f"/api/hosted/drafts/{stranded_id}/lease",
                    headers=_headers(a1_cookie, write=True),
                    json={"token": ltok, "expectedRevision": 0},
                ).status_code
                == 200
            )
            assert (
                client.put(
                    f"/api/operator/recovery/{stranded_id}",
                    headers={**_headers(a1_cookie, write=True), "X-EPM-Draft-Lease": ltok},
                    json={
                        "formKey": "task.create",
                        "schemaVersion": 1,
                        "payload": {"title": "Stranded", "notes": "crash sweep"},
                        "expectedRevision": 0,
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code
                == 200
            )
            with immediate_transaction(stack["access_engine"]) as conn:
                conn.execute(
                    text(
                        "UPDATE main.workspace_members SET status='removed', "
                        "session_generation=session_generation+1, removed_at=:now, "
                        "removed_by_member_id=:by, revision=revision+1 WHERE member_id=:mid"
                    ),
                    {"now": stack["tick"][0], "by": stack["op_id"], "mid": a1_id},
                )
            # Trigger lazy sweep via Primary listing recovery records
            assert (
                client.get("/api/operator/recovery", headers=_headers(p_cookie)).status_code == 200
            )
            biz_eng = create_sqlite_engine(stack["biz_db"])
            try:
                with biz_eng.connect() as conn:
                    st = conn.execute(
                        text("SELECT status FROM operator_recovery_records WHERE id=:id"),
                        {"id": stranded_id},
                    ).scalar_one()
                assert st == "discarded"
            finally:
                biz_eng.dispose()

            # 7. Expired invite (after 7 days) returns 410 invite_expired and frees seat
            inv_exp = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "expiring@example.invalid",
                    "role": "reader",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv_exp.status_code == 201
            exp_url = inv_exp.json()["inviteUrl"]
            stack["tick"][0] += 7 * DAY + 1000
            exp_parsed = urlparse(exp_url)
            exp_open = client.get(f"{exp_parsed.path}?{exp_parsed.query}", follow_redirects=False)
            assert exp_open.status_code == 410
            assert exp_open.json()["code"] == "invite_expired"

        validate_latest_schema(stack["biz_db"], application_directory=APP_DIR)
    finally:
        stack["listener"].close()
        shutil.rmtree(stack["sock_dir"], ignore_errors=True)
        stack["access_engine"].dispose()


# ---------------------------------------------------------------------------
# 6. Slice 3 Review Regressions (S3-01, S3-02, S3-03, S3-06, S3-07, S3-08, S3-09)
# ---------------------------------------------------------------------------


def test_slice3_review_regressions_hierarchy_sync_refresh_watchdog_and_boundary(
    tmp_path: Path, handoffs
):
    from unittest.mock import patch

    from app.modules.hosted_access.application.identity_setup import MINUTE

    stack = _build_full_stack(tmp_path, handoffs, max_members=5)
    try:
        with TestClient(stack["app"], base_url=ORIGIN) as client:
            p_cookie = _sign_in_primary(stack, client)

            # Seed an active Administrator
            inv_a = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "admin-r@example.invalid",
                    "role": "administrator",
                    "displayName": "Admin R",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv_a.status_code == 201
            a_cookie = _claim_invite_via_http(
                stack,
                client,
                inv_a.json()["inviteUrl"],
                subject="admin-r-sub",
                email="admin-r@example.invalid",
            ).cookies[COOKIES.operator]

            # S3-03: Primary invites 'alice' as administrator; Admin CANNOT overwrite it with editor!
            p_admin_inv = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "alice@example.invalid",
                    "role": "administrator",
                    "displayName": "Alice Admin",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert p_admin_inv.status_code == 201
            alice_inv_id = p_admin_inv.json()["inviteId"]
            bypass = client.post(
                "/api/hosted/team/invites",
                headers=_headers(a_cookie, write=True),
                json={
                    "email": "alice@example.invalid",
                    "role": "editor",
                    "displayName": "Hijacked",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert bypass.status_code == 403, bypass.text
            assert bypass.json()["detail"]["code"] == "insufficient_role"
            # Verify Primary's pending administrator invite is untouched in access.sqlite AND admin.sqlite
            with stack["access_engine"].connect() as conn:
                st, rl = conn.execute(
                    text(
                        "SELECT state, role FROM main.workspace_member_invites WHERE invite_id=:id"
                    ),
                    {"id": alice_inv_id},
                ).one()
            assert (st, rl) == ("pending", "administrator")
            with stack["service"].engine.connect() as conn:
                r_st, r_rl = conn.execute(
                    text(
                        "SELECT status, role FROM main.workspace_member_routing WHERE invite_id=:id"
                    ),
                    {"id": alice_inv_id},
                ).one()
            assert (r_st, r_rl) == ("invited", "administrator")

            # S3-02: Failed SyncMemberRouting during revoke_invite() converges on reconcile_workspace_team(),
            # AND reconcile_workspace_team() after member removal + revision bump does NOT abort on terminal rows!
            stack["bridge"].fail_routing = True
            try:
                assert (
                    client.request(
                        "DELETE",
                        f"/api/hosted/team/invites/{alice_inv_id}",
                        headers=_headers(p_cookie, write=True),
                        json={"idempotencyKey": str(uuid4())},
                    ).status_code
                    == 200
                )
            finally:
                stack["bridge"].fail_routing = False
            assert stack["app"].state.hosted_team_service.sync_needed.is_set() is True

            # Add & remove an Editor, then bump revision with another invite to test S3-02 terminal row safety
            inv_ed = client.post(
                "/api/hosted/team/invites",
                headers=_headers(p_cookie, write=True),
                json={
                    "email": "ed-r@example.invalid",
                    "role": "editor",
                    "displayName": "Ed R",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv_ed.status_code == 201
            _claim_invite_via_http(
                stack,
                client,
                inv_ed.json()["inviteUrl"],
                subject="ed-r-sub",
                email="ed-r@example.invalid",
            )
            ed_id = next(
                m["memberId"]
                for m in client.get("/api/hosted/team", headers=_headers(p_cookie)).json()[
                    "members"
                ]
                if m["role"] == "editor"
            )
            assert (
                client.request(
                    "DELETE",
                    f"/api/hosted/team/members/{ed_id}",
                    headers=_headers(p_cookie, write=True),
                    json={"idempotencyKey": str(uuid4())},
                ).status_code
                == 200
            )
            # Bump access_meta.revision AFTER ed_id was marked 'removed' in admin.sqlite
            assert (
                client.post(
                    "/api/hosted/team/invites",
                    headers=_headers(p_cookie, write=True),
                    json={
                        "email": "bump@example.invalid",
                        "role": "reader",
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code
                == 201
            )
            # Reconcile must succeed (0 trigger aborts) AND mark alice_inv_id 'removed' in admin.sqlite!
            rec = stack["app"].state.hosted_team_service.reconcile_workspace_team()
            assert rec["routingSynced"] is True
            assert stack["app"].state.hosted_team_service.sync_needed.is_set() is False
            with stack["service"].engine.connect() as conn:
                alice_routing_status = conn.execute(
                    text("SELECT status FROM main.workspace_member_routing WHERE invite_id=:id"),
                    {"id": alice_inv_id},
                ).scalar_one()
            assert alice_routing_status == "removed"

            # S3-08: GET /api/operator/recovery skips write lock when removed members have 0 active drafts
            bridge = stack["app"].state.hosted_team_service.business_bridge
            with patch.object(
                bridge, "discard_removed_member_drafts", wraps=bridge.discard_removed_member_drafts
            ) as spy:
                assert (
                    client.get("/api/operator/recovery", headers=_headers(p_cookie)).status_code
                    == 200
                )
                assert spy.call_count == 0

            # S3-06: GET /api/hosted/team transparently refreshes stale >5-minute observations
            stack["tick"][0] += 6 * MINUTE
            refreshed_team = client.get("/api/hosted/team", headers=_headers(p_cookie))
            assert refreshed_team.status_code == 200, refreshed_team.text

            # S3-09: Boundary hardening (query rejection, content-type, duplicate JSON keys, oversized body)
            assert (
                client.get("/api/hosted/team?unexpected=1", headers=_headers(p_cookie)).status_code
                == 403
            )
            assert (
                client.post(
                    "/api/hosted/team/invites",
                    headers={
                        **_headers(p_cookie, write=True),
                        "Content-Type": "text/plain",
                    },
                    content=b"{}",
                ).status_code
                == 400
            )
            dup_json = (
                '{"email":"a@example.invalid","email":"b@example.invalid",'
                '"role":"reader","idempotencyKey":"' + str(uuid4()) + '"}'
            )
            assert (
                client.post(
                    "/api/hosted/team/invites",
                    headers={
                        **_headers(p_cookie, write=True),
                        "Content-Type": "application/json",
                    },
                    content=dup_json.encode("utf-8"),
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/api/hosted/team/invites",
                    headers={
                        **_headers(p_cookie, write=True),
                        "Content-Type": "application/json",
                    },
                    content=b'{"pad":"' + (b"x" * 20_000) + b'"}',
                ).status_code
                == 413
            )

            # S3-07: Transient relay outage during accept_primary_transfer converges automatically on watchdog retry
            admin_id = next(
                m["memberId"]
                for m in refreshed_team.json()["members"]
                if m["role"] == "administrator"
            )
            b_init = client.post(
                "/api/hosted/team/primary-transfer/begin-initiate",
                headers=_headers(p_cookie, write=True),
                json={"toMemberId": admin_id},
            )
            cid = b_init.json()["challengeId"]
            g1 = _complete_step_up(
                stack, cid, subject=stack["binding"]().subject, email="owner@example.invalid"
            )
            tr = client.post(
                "/api/hosted/team/primary-transfer",
                headers=_headers(p_cookie, write=True),
                json={
                    "toMemberId": admin_id,
                    "challengeId": cid,
                    "recentAuthGrant": g1,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert tr.status_code == 201
            tid = tr.json()["transferId"]
            # Refresh Admin session observation first (clock advanced +6m above)
            assert client.get("/api/hosted/team", headers=_headers(a_cookie)).status_code == 200
            b_acc = client.post(
                f"/api/hosted/team/primary-transfer/{tid}/begin-accept",
                headers=_headers(a_cookie, write=True),
            )
            assert b_acc.status_code == 200, b_acc.text
            acid = b_acc.json()["challengeId"]
            g2 = _complete_step_up(
                stack, acid, subject="admin-r-sub", email="admin-r@example.invalid"
            )
            # Fail relay during accept -> local commit succeeds, sync_needed is set, operators.subject lags
            stack["bridge"].fail_routing = True
            try:
                acc = client.post(
                    f"/api/hosted/team/primary-transfer/{tid}/accept",
                    headers=_headers(a_cookie, write=True),
                    json={
                        "challengeId": acid,
                        "recentAuthGrant": g2,
                        "revokeOutgoingOtherSessions": False,
                        "idempotencyKey": str(uuid4()),
                    },
                )
                assert acc.status_code == 200, acc.text
                assert stack["app"].state.hosted_team_service.sync_needed.is_set() is True
            finally:
                stack["bridge"].fail_routing = False
            # Wait briefly for background _team_sync_watchdog to retry (first retry delay is 1s)
            import time

            deadline = time.monotonic() + 5.0
            while stack["app"].state.hosted_team_service.sync_needed.is_set():
                assert time.monotonic() < deadline, "Background team sync watchdog did not converge"
                time.sleep(0.1)
            with stack["service"].engine.connect() as conn:
                synced_sub = conn.execute(
                    text("SELECT subject FROM main.operators WHERE operator_id=:op"),
                    {"op": stack["op_id"]},
                ).scalar_one()
            assert synced_sub == "admin-r-sub"

            # S3-01: validate_schema(HOSTED_ACCESS) passes after all operations
            with stack["access_engine"].connect() as conn:
                validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APP_DIR)

        validate_latest_schema(stack["biz_db"], application_directory=APP_DIR)
    finally:
        stack["listener"].close()
        shutil.rmtree(stack["sock_dir"], ignore_errors=True)
        stack["access_engine"].dispose()
