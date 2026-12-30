"""Isolated non-production multi-user fixture harness for SEC-002 dev & Playwright E2E."""

from __future__ import annotations

import json
import os
import socket
import tempfile
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from time import time
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import Engine, text

from app.bootstrap.api import create_app
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.managed_business import ManagedBusinessInputs
from app.modules.hosted_access.application.configuration import WORKSPACE_BYTES
from app.modules.hosted_access.application.handoff_channel import (
    ActivateMemberRouting,
    ReserveMemberRouting,
    SyncMemberRouting,
)
from app.modules.hosted_access.application.identity_evidence import (
    HandoffEvidence,
    IdentityBinding,
    ManagedObservation,
    RecentAuthGrant,
    SessionObservationGrant,
)
from app.modules.hosted_access.application.identity_setup import DAY, MINUTE
from app.modules.hosted_access.application.managed_provider import email_key
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    Claim,
    Enable,
    InitializeDisabled,
    SourceCommand,
)
from app.modules.hosted_access.application.storage_budget import HostedStorageBudget, StorageFacts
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
from app.modules.hosted_admin.infrastructure.admin_control import AdminControlService
from app.modules.hosted_admin.infrastructure.break_glass import (
    AdminBreakGlassService,
    StageBreakGlassInput,
)
from app.modules.hosted_admin.infrastructure.member_routing import MemberRoutingService
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    WorkspacePolicy,
    policy_id_for,
    seed_workspace_policy,
)
from app.modules.hosted_admin.infrastructure.schema_store import DeploymentMetadata, bind_deployment
from app.modules.workspace.application.service import WorkspaceService
from app.modules.workspace.infrastructure.hosted_recovery import reconcile_restored_member_profiles
from app.modules.workspace.infrastructure.portable_export import (
    PortableExportConfig,
    StreamedPortableExporter,
    provision_shared_export_spool,
)
from app.platform.hosted_contracts.authority import AdminAuthority, ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.workspace_guard import FileWorkspaceGuard

HARNESS_OPT_IN_ENV = "EPM_ENABLE_MULTI_USER_FIXTURE_HARNESS"
PRODUCTION_ENV_VALUES = frozenset({"production", "prod"})
HARNESS_ISSUER = "identity-epmdemo-v1"
HARNESS_ORIGIN = "https://synthetic-team.example.invalid"
HARNESS_CENTRAL_ORIGIN = "https://login.synthetic.example.invalid"
APP_DIR = Path(__file__).resolve().parents[6]
COOKIES = IdentityCookiePolicy()

SEEDED_ROLES: tuple[tuple[str, str, str, str], ...] = (
    ("primary", "primary@example.invalid", "sub-primary", "Primary Owner"),
    ("administrator", "admin@example.invalid", "sub-admin", "Alex Admin"),
    ("editor", "editor@example.invalid", "sub-editor", "Sam Editor"),
    ("reader", "reader@example.invalid", "sub-reader", "Pat Reader"),
)


def assert_non_production_harness_allowed(env: Mapping[str, str] | None = None) -> None:
    """Hard-block fixture harness startup in production or without explicit opt-in."""
    source = os.environ if env is None else env
    epm_env = source.get("EPM_ENV", "").strip().lower()
    if epm_env in PRODUCTION_ENV_VALUES:
        raise RuntimeError(
            "SEC-002 multi-user fixture harness is forbidden when EPM_ENV=production."
        )
    if source.get(HARNESS_OPT_IN_ENV, "").strip() != "1":
        raise RuntimeError(
            f"Set {HARNESS_OPT_IN_ENV}=1 in a non-production environment to run "
            "the SEC-002 multi-user fixture harness."
        )


def _sha256_hex(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class _GrantRequest:
    subject: str
    session_id: str
    challenge_id: str
    request_hash: str
    now: int


@dataclass(frozen=True, slots=True, kw_only=True)
class _BootstrapSpec:
    binding: IdentityBinding
    policy_id: str
    max_members: int
    tick: list[int]
    guard_path: Path


@dataclass(frozen=True, slots=True, kw_only=True)
class _RouteContext:
    state: MultiUserHarnessState
    binding_getter: Callable[[], IdentityBinding]
    central_signer: IdentitySigner
    central_relay: _HarnessCentralRelay
    admin_break_glass: AdminBreakGlassService
    admin_id: str


@dataclass
class MultiUserHarnessState:
    app: FastAPI
    operator_app: FastAPI
    origin: str
    operator_id: str
    workspace_id: str
    access_engine: Engine
    admin_engine: Engine
    workspace_service: WorkspaceService
    members_by_role: dict[str, str]
    cookies_by_member: dict[str, str]
    tick: list[int]


def _managed_observation(
    binding: IdentityBinding, subject: str, now: int, managed_session_id: str | None = None
) -> ManagedObservation:
    return ManagedObservation(
        managed_session_id=managed_session_id or str(uuid4()),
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
    )


def _sign_recent_grant(signer: IdentitySigner, binding: IdentityBinding, req: _GrantRequest) -> str:
    grant = RecentAuthGrant(
        key_id=signer.key_id,
        binding=binding,
        operation_id=req.challenge_id,
        request_hash=req.request_hash,
        nonce_hash=_sha256_hex(req.challenge_id),
        issued_at=req.now,
        expires_at=req.now + 4 * MINUTE,
        session_id=req.session_id,
        managed=_managed_observation(binding, req.subject, req.now),
        actor_issuer=binding.issuer,
        actor_subject=req.subject,
    )
    return signer.sign(grant).get_secret_value()


class _HarnessCentralRelay:
    """In-process Central/Admin bridge backed by real MemberRoutingService on admin.sqlite."""

    def __init__(
        self,
        routing: MemberRoutingService,
        binding_getter: Callable[[], IdentityBinding],
        signer: IdentitySigner,
        clock: Callable[[], int],
    ) -> None:
        self.routing = routing
        self.binding_getter = binding_getter
        self.signer = signer
        self.clock = clock

    def refresh_status(self, binding: IdentityBinding, session_id: str, managed_id: str) -> str:
        now = self.clock()
        op_id = str(uuid4())
        grant = SessionObservationGrant(
            key_id=self.signer.key_id,
            binding=binding,
            operation_id=op_id,
            request_hash=_sha256_hex(f"{session_id}:{managed_id}"),
            nonce_hash=_sha256_hex(op_id),
            issued_at=now,
            expires_at=now + 4 * MINUTE,
            managed=_managed_observation(binding, binding.subject, now, managed_id),
        )
        return self.signer.sign(grant)

    def reserve(self, _token, _grant) -> None:
        return None

    def acknowledge(self, _receipt) -> None:
        return None

    def request_unit_refresh(self) -> None:
        return None

    def reconcile_revocation(self, *_args, **_kwargs) -> dict[str, str]:
        return {"state": "confirmed"}

    def reserve_member_routing(self, **kwargs):
        return self.routing.reserve(ReserveMemberRouting(binding=self.binding_getter(), **kwargs))

    def activate_member_routing(self, **kwargs):
        return self.routing.activate(ActivateMemberRouting(binding=self.binding_getter(), **kwargs))

    def sync_member_routing(self, **kwargs):
        return self.routing.sync(SyncMemberRouting(binding=self.binding_getter(), **kwargs))


def _seed_admin_store(
    admin_engine: Engine, binding: IdentityBinding, admin_id: str, now: int, max_members: int
) -> str:
    with immediate_transaction(admin_engine) as conn:
        bind_deployment(
            conn,
            DeploymentMetadata(
                deployment_id=binding.deployment_id,
                public_base_domain="synthetic.example.invalid",
                login_origin=HARNESS_CENTRAL_ORIGIN,
                registry_generation=1,
                created_at=now,
            ),
            application_directory=APP_DIR,
        )
        policy, _ = seed_workspace_policy(
            conn,
            WorkspacePolicy(
                policy_id=policy_id_for(binding.deployment_id, "starter", 1),
                plan_code="starter",
                policy_version=1,
                max_units=25,
                max_members=max_members,
                storage_mode="unmetered_fair_use",
                usable_bytes=None,
                backup_interval_seconds=86_400,
                retained_nightly_points=7,
                keep_warm=1,
                is_test_only=1,
                created_at=now,
            ),
            application_directory=APP_DIR,
        )
        conn.execute(
            text(
                "INSERT INTO main.admin_principals ("
                "principal_id, issuer, subject, enabled, session_generation, revision, created_at"
                ") VALUES (:id, :issuer, 'admin-sub', 1, 1, 1, :now)"
            ),
            {"id": admin_id, "issuer": HARNESS_ISSUER, "now": now},
        )
        conn.execute(
            text(
                "INSERT INTO main.operators ("
                "operator_id, workspace_id, display_name, invited_email, email_key, "
                "workspace_slug, issuer, subject, desired_policy_id, desired_access, "
                "setup_state, support_contact, access_epoch, revision, created_at, updated_at"
                ") VALUES ("
                ":op, :ws, 'Synthetic Team', 'primary@example.invalid', :ek, 'synthetic-team', "
                ":issuer, 'sub-primary', :pid, 'enabled', 'active', 'support@example.invalid', "
                "1, 1, :now, :now)"
            ),
            {
                "op": binding.scope.operator_id,
                "ws": binding.scope.workspace_id,
                "ek": email_key(HARNESS_ISSUER, "primary@example.invalid"),
                "issuer": HARNESS_ISSUER,
                "pid": policy.policy_id,
                "now": now,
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
                ":op, :ws, :pid, 'active', :now, NULL, 1, 'pilot_grant', NULL, 'confirmed', "
                ":pid, 'starter', 1, 25, :mm, 'unmetered_fair_use', 'active', :now, NULL, 1, "
                "'source-receipt:init', :now, :now, :now, 1)"
            ),
            {
                "op": binding.scope.operator_id,
                "ws": binding.scope.workspace_id,
                "pid": policy.policy_id,
                "mm": max_members,
                "now": now,
            },
        )
    return policy.policy_id


def _bootstrap_lifecycle(access_engine: Engine, spec: _BootstrapSpec) -> SourceLifecycle:
    @contextmanager
    def mutation():
        with immediate_transaction(access_engine) as conn:
            yield conn

    class _Proof:
        def verify(self, command, b):
            return LifecycleProof(
                binding=b,
                request_hash=command.reference().request_hash,
                expires_at=spec.tick[0] + 60_000,
                email_key=email_key(HARNESS_ISSUER, "primary@example.invalid"),
                assignment_revision=1,
            )

    lifecycle = SourceLifecycle(
        access_engine,
        mutation=mutation,
        binding=lambda: spec.binding,
        clock=lambda: spec.tick[0],
        proof_owner=_Proof(),
        workspace_guard=FileWorkspaceGuard(spec.guard_path),
        active_unit_count=lambda: 0,
    )
    service_actor = ServiceAuthority(
        deployment_id=spec.binding.deployment_id,
        scope=spec.binding.scope,
        service="admin",
        authenticated_channel_ref="harness",
    )
    policy = AdmittedWorkspacePolicy(
        policy_id=spec.policy_id,
        plan_code="starter",
        policy_version=1,
        max_units=25,
        max_members=spec.max_members,
        storage_mode="unmetered_fair_use",
        usable_bytes=None,
        subscription_lifecycle="active",
        subscription_effective_at=spec.tick[0] - 10_000,
        subscription_expires_at=None,
        policy_revision=1,
        admission_hash="a" * 64,
    )
    commands = (
        (
            "initialize_disabled",
            InitializeDisabled(
                binding_id=spec.binding.binding_id, policy=policy, assignment_id=str(uuid4())
            ),
            1,
        ),
        (
            "claim",
            Claim(
                invitation_id=str(uuid4()),
                verified_identity_ref="claim-1",
                readiness_proof_ref="ready-1",
            ),
            1,
        ),
        ("enable", Enable(readiness_proof_ref="ready-1"), 2),
    )
    for kind, payload, rev in commands:
        intent = CommandIntent(
            deployment_id=spec.binding.deployment_id,
            scope=spec.binding.scope,
            kind=kind,
            expected_revision=rev,
            access_epoch=1,
            payload=payload,
        )
        lifecycle.execute(
            service_actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key=str(uuid4()),
                intent=intent,
                request_hash=semantic_hash(intent),
            ),
        )
    return lifecycle


def _seed_team_members(
    access_engine: Engine,
    admin_engine: Engine,
    business_db: Path,
    binding: IdentityBinding,
    now: int,
) -> dict[str, str]:
    members_by_role: dict[str, str] = {"primary": binding.scope.operator_id}
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "UPDATE main.workspace_members SET display_name='Primary Owner', "
                "revision=revision+1 WHERE member_id=:mid"
            ),
            {"mid": binding.scope.operator_id},
        )
        for role, addr, subject, display_name in SEEDED_ROLES[1:]:
            mid = str(uuid4())
            members_by_role[role] = mid
            conn.execute(
                text(
                    "INSERT INTO main.workspace_members ("
                    "member_id, operator_id, issuer, subject, email_key, display_name, "
                    "role, status, session_generation, invited_by_member_id, joined_at, "
                    "removed_at, removed_by_member_id, revision"
                    ") VALUES ("
                    ":mid, :op, :issuer, :sub, :ek, :name, :role, 'active', 1, :inviter, :now, "
                    "NULL, NULL, 1)"
                ),
                {
                    "mid": mid,
                    "op": binding.scope.operator_id,
                    "issuer": HARNESS_ISSUER,
                    "sub": subject,
                    "ek": email_key(HARNESS_ISSUER, addr),
                    "name": display_name,
                    "role": role,
                    "inviter": binding.scope.operator_id,
                    "now": now,
                },
            )
    with immediate_transaction(admin_engine) as conn:
        for role, addr, subject, _ in SEEDED_ROLES:
            conn.execute(
                text(
                    "INSERT INTO main.workspace_member_routing ("
                    "routing_id, operator_id, member_id, invite_id, issuer, subject, email_key, "
                    "role, status, claimed_at, expires_at, reservation_expires_at, "
                    "source_revision, updated_at"
                    ") VALUES ("
                    ":rid, :op, :mid, NULL, :issuer, :sub, :ek, :role, 'active', :now, "
                    "NULL, NULL, 3, :now)"
                ),
                {
                    "rid": str(uuid4()),
                    "op": binding.scope.operator_id,
                    "mid": members_by_role[role],
                    "issuer": HARNESS_ISSUER,
                    "sub": subject,
                    "ek": email_key(HARNESS_ISSUER, addr),
                    "role": role,
                    "now": now,
                },
            )
    reconcile_restored_member_profiles(access_engine, business_db, clock=lambda: now)
    return members_by_role


def _mint_member_session(access_engine: Engine, member_id: str, now: int) -> str:
    cookie = token_urlsafe(32)
    csrf = DestinationIdentity.csrf_token(cookie)
    with immediate_transaction(access_engine) as conn:
        meta = conn.execute(text("SELECT * FROM main.access_meta WHERE id=1")).mappings().one()
        member = (
            conn.execute(
                text(
                    "SELECT * FROM main.workspace_members WHERE member_id=:mid AND status='active'"
                ),
                {"mid": member_id},
            )
            .mappings()
            .one_or_none()
        )
        if member is None:
            raise HTTPException(status_code=404, detail="Active member not found.")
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
                ":sh, :ch, :mid, :mgen, :sub, :hid, :gen, :ep, :now, "
                ":exp, :exp, :now, NULL, :sid, :msid, 1, :exp, :exp, 0, 'Harness Browser', NULL)"
            ),
            {
                "sh": _sha256_hex(cookie),
                "ch": _sha256_hex(csrf),
                "mid": member_id,
                "mgen": int(member["session_generation"]),
                "sub": member["subject"],
                "hid": str(uuid4()),
                "gen": int(meta["session_generation"]),
                "ep": int(meta["access_epoch"]),
                "now": now,
                "exp": now + DAY,
                "sid": str(uuid4()),
                "msid": str(uuid4()),
            },
        )
    return cookie


class _StepUpBody(BaseModel):
    challengeId: str
    role: str | None = None
    memberId: str | None = None


class _InviteClaimBody(BaseModel):
    inviteUrl: str
    email: str
    displayName: str = "New Member"


class _StageBreakGlassBody(BaseModel):
    targetMemberId: str
    reasonRef: str = "harness-consent-ref"
    emergencyOverride: bool = False


def _cookie_redirect(origin: str, cookie: str, next_path: str) -> RedirectResponse:
    target = next_path if next_path.startswith("/") else "/home"
    response = RedirectResponse(f"{origin}{target}", status_code=303)
    response.headers["set-cookie"] = (
        f"{COOKIES.operator}={cookie}; Path=/; Secure; HttpOnly; SameSite=Lax"
    )
    return response


def _register_session_routes(harness: FastAPI, ctx: _RouteContext) -> None:
    @harness.get("/__test__/ready")
    def ready():
        return {
            "now": ctx.state.tick[0],
            "operatorId": ctx.state.operator_id,
            "workspaceId": ctx.state.workspace_id,
            "members": ctx.state.members_by_role,
        }

    @harness.get("/__test__/switch/{role}")
    def switch_role(role: str, next: str = "/home", fresh: int = 0):
        member_id = ctx.state.members_by_role.get(role, role)
        cookie = (
            _mint_member_session(ctx.state.access_engine, member_id, ctx.state.tick[0])
            if fresh or member_id not in ctx.state.cookies_by_member
            else ctx.state.cookies_by_member[member_id]
        )
        ctx.state.cookies_by_member[member_id] = cookie
        return _cookie_redirect(ctx.state.origin, cookie, next)

    @harness.get("/__test__/session-cookie/{member_id}")
    def set_member_cookie(member_id: str, next: str = "/home"):
        cookie = ctx.state.cookies_by_member.get(member_id) or _mint_member_session(
            ctx.state.access_engine, member_id, ctx.state.tick[0]
        )
        ctx.state.cookies_by_member[member_id] = cookie
        return _cookie_redirect(ctx.state.origin, cookie, next)


def _resolve_challenge_actor(conn, challenge, target_mid: str | None) -> tuple[str, str]:
    session_id = str(challenge["session_id"])
    if target_mid is not None:
        row = (
            conn.execute(
                text("SELECT subject FROM main.workspace_members WHERE member_id=:mid"),
                {"mid": target_mid},
            )
            .mappings()
            .one()
        )
        return session_id, str(row["subject"])
    row = (
        conn.execute(
            text(
                "SELECT m.subject FROM main.access_sessions s "
                "JOIN main.workspace_members m ON m.member_id=s.member_id "
                "WHERE s.session_id=:sid LIMIT 1"
            ),
            {"sid": session_id},
        )
        .mappings()
        .one()
    )
    return session_id, str(row["subject"])


def _register_auth_and_team_routes(harness: FastAPI, ctx: _RouteContext) -> None:
    @harness.post("/__test__/step-up")
    def issue_step_up(body: _StepUpBody):
        with ctx.state.access_engine.connect() as conn:
            challenge = (
                conn.execute(
                    text("SELECT * FROM main.source_recent_challenges WHERE challenge_id=:cid"),
                    {"cid": body.challengeId},
                )
                .mappings()
                .one_or_none()
            )
            if challenge is None:
                raise HTTPException(status_code=404, detail="Challenge not found.")
            target_mid = body.memberId or (
                ctx.state.members_by_role.get(body.role) if body.role else None
            )
            session_id, subject = _resolve_challenge_actor(conn, challenge, target_mid)
        grant = _sign_recent_grant(
            ctx.central_signer,
            ctx.binding_getter(),
            _GrantRequest(
                subject=subject,
                session_id=session_id,
                challenge_id=body.challengeId,
                request_hash=str(challenge["request_hash"]),
                now=ctx.state.tick[0],
            ),
        )
        return {"grant": grant}

    @harness.post("/__test__/invite-claim")
    def claim_invite(body: _InviteClaimBody):
        team = ctx.state.operator_app.state.hosted_team_service
        destination = team.sessions.destination
        tokens = parse_qs(urlparse(body.inviteUrl).query).get("token", [])
        if not tokens:
            raise HTTPException(status_code=400, detail="Missing invite token in URL.")
        start = destination.begin_invite(tokens[0])
        now = ctx.state.tick[0]
        binding = ctx.binding_getter()
        subject = f"sub-invite-{uuid4().hex[:10]}"
        handoff_id = str(uuid4())
        handoff = HandoffEvidence(
            key_id=ctx.central_signer.key_id,
            binding=binding,
            operation_id=handoff_id,
            request_hash=_sha256_hex(handoff_id),
            nonce_hash=_sha256_hex(start.attempt.attempt_id),
            issued_at=now,
            expires_at=now + 4 * MINUTE,
            handoff_id=handoff_id,
            attempt_id=str(uuid4()),
            source_attempt_id=start.attempt.attempt_id,
            source_browser_hash=start.attempt.browser_challenge_hash,
            managed=_managed_observation(binding, subject, now),
            actor_issuer=binding.issuer,
            actor_subject=subject,
            actor_email_key=email_key(binding.issuer, body.email),
        )
        creds = destination.redeem(
            ctx.central_signer.sign(handoff),
            start.challenge.get_secret_value(),
            ctx.central_relay,
            device_label="Invited Browser",
        )
        with ctx.state.access_engine.connect() as conn:
            member_row = (
                conn.execute(
                    text(
                        "SELECT member_id, display_name FROM main.workspace_members "
                        "WHERE operator_id=:op AND subject=:sub AND status='active'"
                    ),
                    {"op": ctx.state.operator_id, "sub": subject},
                )
                .mappings()
                .one()
            )
        member_id = str(member_row["member_id"])
        team.reconcile_workspace_team()
        ctx.state.cookies_by_member[member_id] = creds.session.get_secret_value()
        return JSONResponse(
            {
                "memberId": member_id,
                "displayName": str(member_row["display_name"]),
                "cookieSetUrl": f"{ctx.state.origin}/__test__/session-cookie/{member_id}",
            }
        )


def _register_admin_and_restore_routes(harness: FastAPI, ctx: _RouteContext) -> None:
    @harness.post("/__test__/stage-break-glass")
    def stage_break_glass(body: _StageBreakGlassBody):
        actor = AdminAuthority(
            deployment_id=ctx.binding_getter().deployment_id,
            principal_id=ctx.admin_id,
            identity_proof_ref="harness-admin-session",
            mfa_verified_at=ctx.state.tick[0],
        )
        return ctx.admin_break_glass.stage_break_glass(
            actor,
            ctx.state.operator_id,
            StageBreakGlassInput(
                target_kind="promote_admin",
                target_member_id=body.targetMemberId,
                target_email=None,
                reason_ref=body.reasonRef,
                emergency_override=body.emergencyOverride,
                idempotency_key=str(uuid4()),
            ),
        )

    @harness.get("/__test__/break-glass-state")
    def read_break_glass_state():
        with ctx.state.admin_engine.connect() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT break_glass_id, state, target_kind, reason_ref "
                        "FROM main.break_glass_primary_transfers WHERE operator_id=:op "
                        "ORDER BY created_at DESC"
                    ),
                    {"op": ctx.state.operator_id},
                )
                .mappings()
                .all()
            )
        return {"transfers": [dict(row) for row in rows]}

    @harness.post("/__test__/simulate-restore")
    def simulate_restore():
        team = ctx.state.operator_app.state.hosted_team_service
        with immediate_transaction(ctx.state.access_engine) as conn:
            conn.execute(
                text(
                    "UPDATE main.access_meta SET "
                    "session_generation = session_generation + 1, "
                    "restore_generation = restore_generation + 1, "
                    "not_before = :now WHERE id=1"
                ),
                {"now": ctx.state.tick[0] + 1},
            )
            conn.execute(
                text("UPDATE main.access_sessions SET revoked_at=:now WHERE revoked_at IS NULL"),
                {"now": ctx.state.tick[0]},
            )
            conn.execute(
                text(
                    "UPDATE main.primary_transfer_requests "
                    "SET state='cancelled', resolved_at=:now, revision=revision+1 "
                    "WHERE state='pending'"
                ),
                {"now": ctx.state.tick[0]},
            )
        ctx.state.cookies_by_member.clear()
        reconcile_restored_member_profiles(
            ctx.state.access_engine,
            ctx.state.workspace_service.paths.database,
            clock=lambda: ctx.state.tick[0],
        )
        team.reconcile_workspace_team()
        return {"restored": True}


def _build_admin_break_glass(
    admin_engine: Engine,
    binding_getter: Callable[[], IdentityBinding],
    lifecycle: SourceLifecycle,
    tick: list[int],
) -> AdminBreakGlassService:
    def _exec_source(command: SourceCommand):
        current = binding_getter()
        actor = ServiceAuthority(
            deployment_id=current.deployment_id,
            scope=current.scope,
            service="admin",
            authenticated_channel_ref="harness",
        )
        return lifecycle.execute(actor, command)

    control = AdminControlService(
        admin_engine,
        clock=lambda: tick[0],
        issuer=HARNESS_ISSUER,
        application_directory=APP_DIR,
        source_command_executor=_exec_source,
    )
    return AdminBreakGlassService(control)


@contextmanager
def multi_user_fixture_harness(
    tmp_path: Path,
    *,
    web_build_path: Path | None = None,
    origin: str = HARNESS_ORIGIN,
    max_members: int = 10,
    env: Mapping[str, str] | None = None,
):
    """Build a live isolated multi-user hosted workspace harness (non-production only)."""
    assert_non_production_harness_allowed(env)
    now = int(time() * 1000)
    tick = [now]
    dep_id, op_id, binding_id, admin_id = (str(uuid4()) for _ in range(4))
    config_path = tmp_path / "local.json"
    config_path.write_text(json.dumps({"localWorkspacePath": str(tmp_path / "business")}))
    workspace_service = WorkspaceService.from_local_config(config_path)
    ws_id = str(workspace_service.initialize().workspace_id)
    binding = IdentityBinding(
        deployment_id=dep_id,
        scope=WorkspaceScope(operator_id=op_id, workspace_id=ws_id),
        binding_id=binding_id,
        registered_origin_id=str(uuid4()),
        resource_generation=1,
        issuer=HARNESS_ISSUER,
        subject="sub-primary",
        target_origin=origin,
        assignment_revision=1,
        access_epoch=1,
    )
    access_db, admin_db = tmp_path / "access.sqlite", tmp_path / "admin.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=APP_DIR)
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=APP_DIR)
    access_engine, admin_engine = create_sqlite_engine(access_db), create_sqlite_engine(admin_db)
    central_secret, source_secret = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    central_signer = IdentitySigner("central-key", central_secret)
    source_signer = IdentitySigner("source-key", source_secret)
    try:
        policy_id = _seed_admin_store(admin_engine, binding, admin_id, now, max_members)
        lifecycle = _bootstrap_lifecycle(
            access_engine,
            _BootstrapSpec(
                binding=binding,
                policy_id=policy_id,
                max_members=max_members,
                tick=tick,
                guard_path=tmp_path / "guard.lock",
            ),
        )
        members_by_role = _seed_team_members(
            access_engine, admin_engine, workspace_service.paths.database, binding, now
        )
        live_binding = _live_binding(binding, access_engine)
        lifecycle.binding = live_binding
        routing = MemberRoutingService(admin_engine, clock=lambda: tick[0])
        central_relay = _HarnessCentralRelay(routing, live_binding, central_signer, lambda: tick[0])
        admin_break_glass = _build_admin_break_glass(admin_engine, live_binding, lifecycle, tick)
        with (
            tempfile.TemporaryDirectory(dir="/tmp") as sock_dir,
            socket.socket(socket.AF_UNIX) as listener,
        ):
            listener.bind(str(Path(sock_dir) / "source.sock"))
            budget = HostedStorageBudget(
                lambda: StorageFacts(WORKSPACE_BYTES, WORKSPACE_BYTES, 10**10, 9 * 10**9, 10000)
            )
            scratch_dir = tmp_path / "export-scratch"
            scratch_dir.mkdir(mode=0o700, exist_ok=True)
            spool_dir = provision_shared_export_spool(tmp_path / "export-spool", mode=0o1777)
            exporter = StreamedPortableExporter(
                PortableExportConfig(
                    workspace_root=workspace_service.paths.root,
                    scratch_dir=scratch_dir,
                    export_spool_dir=spool_dir,
                )
            )
            operator_app = create_app(
                config_path,
                web_build_path=web_build_path,
                operator_identity_inputs=OperatorIdentityInputs(
                    engine=access_engine,
                    binding=live_binding,
                    signer=source_signer,
                    central_key=lambda *_args: central_secret.public_key(),
                    central=central_relay,
                    clock=lambda: tick[0],
                    listener=listener,
                    relay_uid=os.getuid(),
                    source_origin=origin,
                    central_origin=HARNESS_CENTRAL_ORIGIN,
                    support_contact="support@example.invalid",
                    usage_reader=lambda: None,
                    business=ManagedBusinessInputs(lambda: True, budget, files=True),
                    export_runner=lambda pp, out: exporter.export(pp, out),
                ),
            )
            cookies_by_member = {
                mid: _mint_member_session(access_engine, mid, now)
                for mid in members_by_role.values()
            }
            harness = FastAPI(lifespan=operator_app.router.lifespan_context)
            state = MultiUserHarnessState(
                app=harness,
                operator_app=operator_app,
                origin=origin,
                operator_id=op_id,
                workspace_id=ws_id,
                access_engine=access_engine,
                admin_engine=admin_engine,
                workspace_service=workspace_service,
                members_by_role=members_by_role,
                cookies_by_member=cookies_by_member,
                tick=tick,
            )
            ctx = _RouteContext(
                state=state,
                binding_getter=live_binding,
                central_signer=central_signer,
                central_relay=central_relay,
                admin_break_glass=admin_break_glass,
                admin_id=admin_id,
            )
            _register_session_routes(harness, ctx)
            _register_auth_and_team_routes(harness, ctx)
            _register_admin_and_restore_routes(harness, ctx)
            harness.mount("/", operator_app)
            yield state
    finally:
        access_engine.dispose()
        admin_engine.dispose()
