"""Focused tests for SEC-002 Slice 1: schema, single-member compatibility, capabilities, audit."""

from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    ApplyPolicy,
    Claim,
    Enable,
    InitializeDisabled,
    Rebind,
    SourceCommand,
)
from app.modules.hosted_access.domain.capabilities import (
    BUSINESS_READ_CAPABILITIES,
    BUSINESS_WRITE_CAPABILITIES,
    LOCAL_CAPABILITIES,
    ROLE_CAPABILITIES,
    Capability,
    StandaloneFullCapabilityActor,
    can_manage_target_role,
    capabilities_for_role,
    capability_names_for_role,
    has_capability,
)
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    LifecycleProof,
    SourceLifecycle,
)
from app.modules.hosted_access.infrastructure.source_sessions import SourceSessions
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    bootstrap_workspace_policies,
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
from app.workspace_audit import audit, audit_hosted_assignment

APP_DIR = Path(__file__).resolve().parents[6]
NOW_MS = 1_770_000_000_000
ISSUER = "identity-epmdemo-v1"


def _h(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _snapshot_sqlite(src: Path, dst: Path) -> Path:
    import sqlite3

    dst.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src) as source, sqlite3.connect(dst) as dest:
        source.backup(dest)
    return dst


def _init_store(tmp_path: Path, store: HostedStore, name: str):
    path = tmp_path / name
    initialize_store(store, path, application_directory=APP_DIR)
    return path, create_sqlite_engine(path)


def _seed_access_meta_and_primary(
    conn,
    *,
    dep_id: str,
    op_id: str,
    ws_id: str,
    policy_id: str,
    subject: str = "sub-primary-1",
    email: str = "primary@example.com",
    max_members: int = 5,
) -> str:
    bind_id = str(uuid4())
    email_key = f"{ISSUER}:{email}"
    conn.execute(
        text(
            "INSERT INTO main.access_meta ("
            "id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
            "issuer, subject, email_key, effective_access, access_epoch, session_generation, "
            "not_before, effective_policy_id, plan_code, policy_version, max_units, max_members, "
            "storage_mode, usable_bytes, subscription_lifecycle, subscription_effective_at, "
            "subscription_expires_at, policy_revision, maintenance_operation_id, "
            "restore_generation, revision"
            ") VALUES ("
            "1, :dep, :op, :ws, :bind, 1, :issuer, NULL, :email_key, 'disabled', 1, 1, :now, "
            ":pol, 'starter', 1, 10, :max_members, 'unmetered_fair_use', NULL, 'active', "
            ":now, NULL, 1, NULL, 1, 1)"
        ),
        {
            "dep": dep_id,
            "op": op_id,
            "ws": ws_id,
            "bind": bind_id,
            "issuer": ISSUER,
            "email_key": email_key,
            "now": NOW_MS,
            "pol": policy_id,
            "max_members": max_members,
        },
    )
    conn.execute(
        text(
            "UPDATE main.access_meta SET subject=:subject, effective_access='enabled', revision=2 "
            "WHERE id=1"
        ),
        {"subject": subject},
    )
    conn.execute(
        text(
            "INSERT INTO main.workspace_members ("
            "member_id, operator_id, issuer, subject, email_key, display_name, role, status, "
            "session_generation, invited_by_member_id, joined_at, removed_at, "
            "removed_by_member_id, revision"
            ") VALUES ("
            ":member_id, :op, :issuer, :subject, :email_key, 'Workspace Primary', 'primary', "
            "'active', 1, NULL, :now, NULL, NULL, 1)"
        ),
        {
            "member_id": op_id,
            "op": op_id,
            "issuer": ISSUER,
            "subject": subject,
            "email_key": email_key,
            "now": NOW_MS,
        },
    )
    return op_id


def _insert_member(
    conn,
    *,
    operator_id: str,
    member_id: str | None = None,
    subject: str,
    email: str,
    display_name: str = "Team Member",
    role: str = "editor",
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
            ":mid, :op, :issuer, :subject, :email_key, :name, :role, :status, "
            "1, :invited_by, :now, :removed_at, :removed_by, 1)"
        ),
        {
            "mid": mid,
            "op": operator_id,
            "issuer": ISSUER,
            "subject": subject,
            "email_key": f"{ISSUER}:{email}",
            "name": display_name,
            "role": role,
            "status": status,
            "invited_by": invited_by,
            "now": NOW_MS,
            "removed_at": removed_at,
            "removed_by": removed_by,
        },
    )
    return mid


def _insert_session(conn, *, member_id: str, subject: str, member_gen: int = 1) -> str:
    session_id = str(uuid4())
    conn.execute(
        text(
            "INSERT INTO main.access_sessions ("
            "session_hash, csrf_hash, member_id, member_session_generation, actor_subject, "
            "handoff_id, generation, access_epoch, issued_at, expires_at, managed_valid_until, "
            "last_seen_at, revoked_at, session_id, managed_session_id, "
            "managed_observation_revision, revocation_valid_until, remembered_until, remembered, "
            "display_label, renewed_from_session_id"
            ") VALUES ("
            ":sh, :ch, :mid, :mgen, :sub, :hid, 1, 1, :now, :exp, :exp, :now, NULL, "
            ":sid, :msid, 1, :exp, :exp, 0, 'Browser', NULL)"
        ),
        {
            "sh": _h("sess:" + session_id),
            "ch": _h("csrf:" + session_id),
            "mid": member_id,
            "mgen": member_gen,
            "sub": subject,
            "hid": str(uuid4()),
            "now": NOW_MS,
            "exp": NOW_MS + 3_600_000,
            "sid": session_id,
            "msid": str(uuid4()),
        },
    )
    return session_id


def _insert_recent_challenge(conn, *, session_id: str) -> str:
    challenge_id = str(uuid4())
    conn.execute(
        text(
            "INSERT INTO main.source_recent_challenges ("
            "challenge_id, session_id, request_hash, created_at, expires_at, consumed_at"
            ") VALUES (:cid, :sid, :rh, :now, :exp, :now)"
        ),
        {
            "cid": challenge_id,
            "sid": session_id,
            "rh": _h("challenge:" + challenge_id),
            "now": NOW_MS,
            "exp": NOW_MS + 60_000,
        },
    )
    return challenge_id


# ---------------------------------------------------------------------------
# 1. Capability Registry Tests
# ---------------------------------------------------------------------------


def test_capability_matrix_matches_sec002_spec():
    reader = capabilities_for_role("reader")
    editor = capabilities_for_role("editor")
    admin = capabilities_for_role("administrator")
    primary = capabilities_for_role("primary")

    # Reader: all business reads + files.read + personal state + team summary + accept transfer
    assert BUSINESS_READ_CAPABILITIES <= reader
    assert Capability.FILES_READ in reader
    assert Capability.PREFERENCES_SELF_WRITE in reader
    assert Capability.SESSIONS_SELF_MANAGE in reader
    assert Capability.PROFILE_SELF_WRITE in reader
    assert Capability.TEAM_SELF_LEAVE in reader
    assert Capability.TEAM_READ_SUMMARY in reader
    assert Capability.WORKSPACE_PRIMARY_ACCEPT in reader
    assert not (BUSINESS_WRITE_CAPABILITIES & reader)
    for forbidden in (
        Capability.FILES_WRITE,
        Capability.AI_REVIEW,
        Capability.RECOVERY_SELF_WRITE,
        Capability.TEAM_READ_DETAILS,
        Capability.TEAM_MANAGE_STANDARD,
        Capability.WORKSPACE_EXPORT_FULL,
        Capability.WORKSPACE_RECOVERY_RESTORE,
    ):
        assert forbidden not in reader

    # Editor adds all business writes, evidence writes, AI review, own drafts
    assert reader < editor
    assert BUSINESS_WRITE_CAPABILITIES <= editor
    assert Capability.FILES_WRITE in editor
    assert Capability.AI_REVIEW in editor
    assert Capability.RECOVERY_SELF_WRITE in editor
    assert Capability.TEAM_READ_DETAILS not in editor
    assert Capability.SETTINGS_PROVIDER_CATEGORIES_WRITE not in editor
    assert Capability.RECOVERY_ORPHANED_RECONCILE not in editor

    # Administrator adds operational settings, orphan reconcile, standard team mgmt
    assert editor < admin
    assert Capability.RECOVERY_ORPHANED_RECONCILE in admin
    assert Capability.SETTINGS_PROVIDER_CATEGORIES_WRITE in admin
    assert Capability.SETTINGS_AI_CONFIG_WRITE in admin
    assert Capability.SETTINGS_INTEGRATIONS_WRITE in admin
    assert Capability.PORTALS_GRANTS_MANAGE in admin
    assert Capability.TEAM_READ_DETAILS in admin
    assert Capability.TEAM_MANAGE_STANDARD in admin
    for primary_only in (
        Capability.TEAM_MANAGE_ADMIN,
        Capability.WORKSPACE_PRIMARY_TRANSFER,
        Capability.WORKSPACE_SUBSCRIPTION_MANAGE,
        Capability.WORKSPACE_RECOVERY_RESTORE,
        Capability.WORKSPACE_EXPORT_FULL,
        Capability.WORKSPACE_ERASURE_REQUEST,
    ):
        assert primary_only not in admin
        assert primary_only in primary

    # Primary cannot self-leave or accept a transfer to itself
    assert Capability.TEAM_SELF_LEAVE not in primary
    assert Capability.WORKSPACE_PRIMARY_ACCEPT not in primary

    # Every defined Capability appears in at least one role
    covered = set().union(*ROLE_CAPABILITIES.values())
    assert covered == set(Capability)


def test_capability_helpers_and_standalone_actor():
    assert has_capability("primary", "workspace.recovery.restore")
    assert not has_capability("administrator", "workspace.recovery.restore")
    assert not has_capability("reader", "nonexistent.capability")
    with pytest.raises(ValueError):
        capabilities_for_role("owner")

    assert can_manage_target_role("primary", "administrator")
    assert can_manage_target_role("primary", "editor")
    assert can_manage_target_role("primary", "reader")
    assert not can_manage_target_role("primary", "primary")
    assert not can_manage_target_role("administrator", "administrator")
    assert can_manage_target_role("administrator", "editor")
    assert can_manage_target_role("administrator", "reader")
    assert not can_manage_target_role("editor", "reader")
    assert not can_manage_target_role("reader", "reader")

    names = capability_names_for_role("reader")
    assert names == tuple(sorted(names))

    actor = StandaloneFullCapabilityActor()
    assert actor.mode == "standalone"
    assert actor.capabilities == LOCAL_CAPABILITIES
    assert actor.has(Capability.PORTFOLIO_WRITE)
    assert actor.has("workspace.export.full")
    assert not actor.has(Capability.TEAM_MANAGE_ADMIN)
    assert not actor.has("bogus.cap")


# ---------------------------------------------------------------------------
# 2. Hosted Access Store DDL & Trigger Guards
# ---------------------------------------------------------------------------


def test_access_store_member_invite_transfer_and_session_guards(tmp_path: Path):
    _, engine = _init_store(tmp_path, HostedStore.HOSTED_ACCESS, "access.sqlite")
    dep_id, op_id, ws_id, pol_id = (str(uuid4()) for _ in range(4))
    try:
        with immediate_transaction(engine) as conn:
            primary_id = _seed_access_meta_and_primary(
                conn, dep_id=dep_id, op_id=op_id, ws_id=ws_id, policy_id=pol_id
            )
            admin_id = _insert_member(
                conn,
                operator_id=op_id,
                subject="sub-admin-1",
                email="admin@example.com",
                display_name="Alex Admin",
                role="administrator",
                invited_by=primary_id,
            )
            session_id = _insert_session(conn, member_id=primary_id, subject="sub-primary-1")
            challenge_id = _insert_recent_challenge(conn, session_id=session_id)

        # Reject second active Primary
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                _insert_member(
                    conn,
                    operator_id=op_id,
                    subject="sub-primary-2",
                    email="primary2@example.com",
                    role="primary",
                )

        # Reject @ in display_name
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                _insert_member(
                    conn,
                    operator_id=op_id,
                    subject="sub-bad-name",
                    email="bad@example.com",
                    display_name="bad@example.com",
                )

        # Reject status='removed' without removed_at
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                _insert_member(
                    conn,
                    operator_id=op_id,
                    subject="sub-bad-rem",
                    email="badrem@example.com",
                    status="removed",
                    removed_at=None,
                )

        # Remove admin_id, then reject removed -> active resurrection and DELETE
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "UPDATE main.workspace_members SET status='removed', removed_at=:now, "
                    "removed_by_member_id=:by, session_generation=2, revision=2 "
                    "WHERE member_id=:mid"
                ),
                {"now": NOW_MS + 1000, "by": primary_id, "mid": admin_id},
            )
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "UPDATE main.workspace_members SET status='active', removed_at=NULL, "
                        "removed_by_member_id=NULL, revision=3 WHERE member_id=:mid"
                    ),
                    {"mid": admin_id},
                )
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text("DELETE FROM main.workspace_members WHERE member_id=:mid"),
                    {"mid": admin_id},
                )

        # Re-inviting former email with a brand-new member_id succeeds!
        with immediate_transaction(engine) as conn:
            reinvited_id = _insert_member(
                conn,
                operator_id=op_id,
                subject="sub-admin-1",
                email="admin@example.com",
                display_name="Alex Admin",
                role="administrator",
                invited_by=primary_id,
            )
            assert reinvited_id != admin_id

        # Reject mutating access_sessions.member_id
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text("UPDATE main.access_sessions SET member_id=:mid WHERE session_id=:sid"),
                    {"mid": reinvited_id, "sid": session_id},
                )

        # Invite guards: reject role='primary', duplicate pending email, terminal mutation
        invite_id = str(uuid4())
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO main.workspace_member_invites ("
                        "invite_id, operator_id, email_key, initial_display_name, role, token_hash, "
                        "state, invited_by_member_id, claimed_member_id, created_at, expires_at, "
                        "claimed_at, revoked_at, delivery_mode, revision"
                        ") VALUES ("
                        ":iid, :op, :ek, 'Bad', 'primary', :th, 'pending', :by, NULL, :now, :exp, "
                        "NULL, NULL, 'link_only', 1)"
                    ),
                    {
                        "iid": invite_id,
                        "op": op_id,
                        "ek": f"{ISSUER}:p@example.com",
                        "th": _h("tok-p"),
                        "by": primary_id,
                        "now": NOW_MS,
                        "exp": NOW_MS + 10_000,
                    },
                )

        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.workspace_member_invites ("
                    "invite_id, operator_id, email_key, initial_display_name, role, token_hash, "
                    "state, invited_by_member_id, claimed_member_id, created_at, expires_at, "
                    "claimed_at, revoked_at, delivery_mode, revision"
                    ") VALUES ("
                    ":iid, :op, :ek, 'Ed', 'editor', :th, 'pending', :by, NULL, :now, :exp, "
                    "NULL, NULL, 'link_only', 1)"
                ),
                {
                    "iid": invite_id,
                    "op": op_id,
                    "ek": f"{ISSUER}:ed@example.com",
                    "th": _h("tok-ed-1"),
                    "by": primary_id,
                    "now": NOW_MS,
                    "exp": NOW_MS + 10_000,
                },
            )
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO main.workspace_member_invites ("
                        "invite_id, operator_id, email_key, initial_display_name, role, token_hash, "
                        "state, invited_by_member_id, claimed_member_id, created_at, expires_at, "
                        "claimed_at, revoked_at, delivery_mode, revision"
                        ") VALUES ("
                        ":iid, :op, :ek, 'Ed2', 'reader', :th, 'pending', :by, NULL, :now, :exp, "
                        "NULL, NULL, 'link_only', 1)"
                    ),
                    {
                        "iid": str(uuid4()),
                        "op": op_id,
                        "ek": f"{ISSUER}:ed@example.com",
                        "th": _h("tok-ed-2"),
                        "by": primary_id,
                        "now": NOW_MS,
                        "exp": NOW_MS + 10_000,
                    },
                )

        # Revoke invite -> terminal trigger rejects further update
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "UPDATE main.workspace_member_invites SET state='revoked', revoked_at=:now, "
                    "revision=2 WHERE invite_id=:iid"
                ),
                {"now": NOW_MS + 500, "iid": invite_id},
            )
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "UPDATE main.workspace_member_invites SET state='expired', revoked_at=NULL, "
                        "revision=3 WHERE invite_id=:iid"
                    ),
                    {"iid": invite_id},
                )

        # Primary transfer & break-glass notice single-open guards + terminal immutability
        transfer_id = str(uuid4())
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.primary_transfer_requests ("
                    "transfer_id, operator_id, from_member_id, to_member_id, state, "
                    "initiated_challenge_id, accepted_challenge_id, created_at, expires_at, "
                    "resolved_at, revision"
                    ") VALUES (:tid, :op, :from_id, :to_id, 'pending', :cid, NULL, :now, :exp, "
                    "NULL, 1)"
                ),
                {
                    "tid": transfer_id,
                    "op": op_id,
                    "from_id": primary_id,
                    "to_id": reinvited_id,
                    "cid": challenge_id,
                    "now": NOW_MS,
                    "exp": NOW_MS + 60_000,
                },
            )
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO main.primary_transfer_requests ("
                        "transfer_id, operator_id, from_member_id, to_member_id, state, "
                        "initiated_challenge_id, accepted_challenge_id, created_at, expires_at, "
                        "resolved_at, revision"
                        ") VALUES (:tid, :op, :from_id, :to_id, 'pending', :cid, NULL, :now, :exp, "
                        "NULL, 1)"
                    ),
                    {
                        "tid": str(uuid4()),
                        "op": op_id,
                        "from_id": primary_id,
                        "to_id": reinvited_id,
                        "cid": challenge_id,
                        "now": NOW_MS,
                        "exp": NOW_MS + 60_000,
                    },
                )
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "UPDATE main.primary_transfer_requests SET state='cancelled', resolved_at=:now, "
                    "revision=2 WHERE transfer_id=:tid"
                ),
                {"now": NOW_MS + 500, "tid": transfer_id},
            )
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "UPDATE main.primary_transfer_requests SET state='expired', revision=3 "
                        "WHERE transfer_id=:tid"
                    ),
                    {"tid": transfer_id},
                )

        # Break-glass notice guard
        bg_id = str(uuid4())
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.access_break_glass_notices ("
                    "break_glass_id, operator_id, target_kind, target_member_id, cooldown_ends_at, "
                    "state, veto_challenge_id, created_at, resolved_at, revision"
                    ") VALUES (:bg, :op, 'promote_admin', :mid, :cool, 'cooldown_pending', NULL, "
                    ":now, NULL, 1)"
                ),
                {
                    "bg": bg_id,
                    "op": op_id,
                    "mid": reinvited_id,
                    "cool": NOW_MS + 7 * 86_400_000,
                    "now": NOW_MS,
                },
            )
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO main.access_break_glass_notices ("
                        "break_glass_id, operator_id, target_kind, target_member_id, cooldown_ends_at, "
                        "state, veto_challenge_id, created_at, resolved_at, revision"
                        ") VALUES (:bg, :op, 'rebind_email', NULL, :cool, 'cooldown_pending', NULL, "
                        ":now, NULL, 1)"
                    ),
                    {"bg": str(uuid4()), "op": op_id, "cool": NOW_MS + 10_000, "now": NOW_MS},
                )
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 3. Admin Store DDL & Policy Catalog Defaults
# ---------------------------------------------------------------------------


def test_admin_store_max_members_routing_and_break_glass_guards(tmp_path: Path):
    _, engine = _init_store(tmp_path, HostedStore.ADMIN, "admin.sqlite")
    dep_id, op_id, ws_id, op2_id, ws2_id = (str(uuid4()) for _ in range(5))
    try:
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.control_meta "
                    "(id, deployment_id, public_base_domain, login_origin, registry_generation, created_at) "
                    "VALUES (1, :dep, 'epmdemo.xyz', 'https://login.epmdemo.xyz', 1, :now)"
                ),
                {"dep": dep_id, "now": NOW_MS},
            )
            policies = bootstrap_workspace_policies(
                conn, created_at=NOW_MS, application_directory=APP_DIR
            )
            assert policies["pilot:v1"][0].max_members == 1
            assert policies["trial:v1"][0].max_members == 5
            assert policies["starter:v1"][0].max_members == 5
            assert policies["growth:v1"][0].max_members == 5
            assert policies["professional:v1"][0].max_members == 5
            assert policies["business:v1"][0].max_members == 10

            pilot_id = policies["pilot:v1"][0].policy_id
            for oid, wid, slug, email in (
                (op_id, ws_id, "alpha", "alpha@example.com"),
                (op2_id, ws2_id, "beta", "beta@example.com"),
            ):
                conn.execute(
                    text(
                        "INSERT INTO main.operators ("
                        "operator_id, workspace_id, display_name, invited_email, email_key, "
                        "workspace_slug, issuer, subject, desired_policy_id, desired_access, "
                        "setup_state, support_contact, access_epoch, revision, created_at, "
                        "updated_at, retired_at"
                        ") VALUES ("
                        ":oid, :wid, 'Op', :email, :ek, :slug, :issuer, NULL, :pid, 'enabled', "
                        "'pending', 'help@epmdemo.xyz', 1, 1, :now, :now, NULL)"
                    ),
                    {
                        "oid": oid,
                        "wid": wid,
                        "email": email,
                        "ek": f"{ISSUER}:{email}",
                        "slug": slug,
                        "issuer": ISSUER,
                        "pid": pilot_id,
                        "now": NOW_MS,
                    },
                )

            # Active routing row for op_id
            r1 = str(uuid4())
            m1 = str(uuid4())
            conn.execute(
                text(
                    "INSERT INTO main.workspace_member_routing ("
                    "routing_id, operator_id, invite_id, member_id, issuer, subject, email_key, "
                    "role, status, expires_at, reservation_expires_at, claimed_at, updated_at, "
                    "source_revision"
                    ") VALUES ("
                    ":rid, :oid, NULL, :mid, :issuer, 'sub-shared', :ek, 'primary', 'active', "
                    "NULL, NULL, :now, :now, 2)"
                ),
                {
                    "rid": r1,
                    "oid": op_id,
                    "mid": m1,
                    "issuer": ISSUER,
                    "ek": f"{ISSUER}:shared@example.com",
                    "now": NOW_MS,
                },
            )

        # v1 single-workspace guard: same (issuer, subject) active in another workspace fails
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO main.workspace_member_routing ("
                        "routing_id, operator_id, invite_id, member_id, issuer, subject, email_key, "
                        "role, status, expires_at, reservation_expires_at, claimed_at, updated_at, "
                        "source_revision"
                        ") VALUES ("
                        ":rid, :oid, NULL, :mid, :issuer, 'sub-shared', :ek, 'editor', 'active', "
                        "NULL, NULL, :now, :now, 1)"
                    ),
                    {
                        "rid": str(uuid4()),
                        "oid": op2_id,
                        "mid": str(uuid4()),
                        "issuer": ISSUER,
                        "ek": f"{ISSUER}:other@example.com",
                        "now": NOW_MS,
                    },
                )

        # Invited routing row can be swept to 'removed' with member_id IS NULL
        r_inv = str(uuid4())
        inv_id = str(uuid4())
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.workspace_member_routing ("
                    "routing_id, operator_id, invite_id, member_id, issuer, subject, email_key, "
                    "role, status, expires_at, reservation_expires_at, claimed_at, updated_at, "
                    "source_revision"
                    ") VALUES ("
                    ":rid, :oid, :iid, NULL, :issuer, NULL, :ek, 'editor', 'invited', "
                    ":exp, :res_exp, NULL, :now, 1)"
                ),
                {
                    "rid": r_inv,
                    "oid": op_id,
                    "iid": inv_id,
                    "issuer": ISSUER,
                    "ek": f"{ISSUER}:pending@example.com",
                    "exp": NOW_MS + 10_000,
                    "res_exp": NOW_MS + 60_000,
                    "now": NOW_MS,
                },
            )
            conn.execute(
                text(
                    "UPDATE main.workspace_member_routing SET status='removed', "
                    "reservation_expires_at=NULL, updated_at=:now WHERE routing_id=:rid"
                ),
                {"now": NOW_MS + 1000, "rid": r_inv},
            )

        # Reject source_revision regression
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "UPDATE main.workspace_member_routing SET source_revision=1 "
                        "WHERE routing_id=:rid"
                    ),
                    {"rid": r1},
                )

        # Validate clean Admin schema
        with engine.begin() as conn:
            validate_schema(conn, HostedStore.ADMIN, application_directory=APP_DIR)
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 4. Business Schema DDL + Workspace Audit (Valid & Inconsistent Data)
# ---------------------------------------------------------------------------


def test_business_member_profiles_preferences_and_workspace_audit(tmp_path: Path):
    ws_root = tmp_path / "workspace"
    ws_service = WorkspaceService(
        LocalConfig(config_path=tmp_path / "workspace.json", workspace_path=ws_root),
        application_directory=APP_DIR,
    )
    ws_id = str(uuid4())
    ws_service.initialize(
        in_place=True,
        assigned_id=ws_service._parse_id(ws_id) if hasattr(ws_service, "_parse_id") else None,
    )
    biz_db = ws_service.paths.database
    engine = create_sqlite_engine(biz_db)
    member_uuid = str(uuid4())
    try:
        # Valid workspace_member_profiles + UUID operator_preferences
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO workspace_member_profiles ("
                    "member_id, display_name, status_label, created_at, updated_at, archived_at"
                    ") VALUES (:mid, 'Jane Doe', 'active', '2026-12-29T00:00:00+00:00', "
                    "'2026-12-29T00:00:00+00:00', NULL)"
                ),
                {"mid": member_uuid},
            )
            conn.execute(
                text(
                    "INSERT INTO operator_preferences ("
                    "id, appearance, destination_order, hidden_destination_ids, revision, updated_at"
                    ") VALUES (:mid, 'dark', "
                    '\'["home","properties","owners","renters","leasing","money","maintenance","providers","settings"]\', '
                    "'[]', 1, '2026-12-29T00:00:00+00:00')"
                ),
                {"mid": member_uuid},
            )

        # Reject @ in workspace_member_profiles.display_name
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO workspace_member_profiles ("
                        "member_id, display_name, status_label, created_at, updated_at, archived_at"
                        ") VALUES (:mid, 'jane@example.com', 'active', '2026-12-29T00:00:00+00:00', "
                        "'2026-12-29T00:00:00+00:00', NULL)"
                    ),
                    {"mid": str(uuid4())},
                )

        # Reject non-UUID/non-'workspace' operator_preferences.id
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO operator_preferences ("
                        "id, appearance, destination_order, hidden_destination_ids, revision, updated_at"
                        ") VALUES ('not-a-uuid', 'light', '[\"home\",\"settings\"]', '[]', 1, "
                        "'2026-12-29T00:00:00+00:00')"
                    )
                )

        # Clean standalone audit passes (after removing un-audited raw preference row so Tier-2 op chain is clean)
        with immediate_transaction(engine) as conn:
            conn.execute(
                text("DELETE FROM operator_preferences WHERE id=:mid"), {"mid": member_uuid}
            )
        validate_latest_schema(biz_db, application_directory=APP_DIR)
    finally:
        engine.dispose()
    snap = _snapshot_sqlite(biz_db, tmp_path / "snapshots" / "business.sqlite")
    checks = audit(snap)
    assert all(c.status in {"passed", "skipped"} for c in checks), checks


# ---------------------------------------------------------------------------
# 5. SourceLifecycle Claim Seeding, Rebind, max_members Downgrade & Session Check
# ---------------------------------------------------------------------------


def test_source_lifecycle_primary_seeding_rebind_and_max_members_downgrade(tmp_path: Path):
    access_path, engine = _init_store(tmp_path, HostedStore.HOSTED_ACCESS, "access.sqlite")
    dep_id, op_id, ws_id, pol_starter, pol_pilot = (str(uuid4()) for _ in range(5))
    bind_id = str(uuid4())
    origin_id = str(uuid4())
    scope = WorkspaceScope(operator_id=op_id, workspace_id=ws_id)
    now = [NOW_MS]
    current_binding = [
        IdentityBinding(
            deployment_id=dep_id,
            scope=scope,
            binding_id=bind_id,
            resource_generation=1,
            assignment_revision=1,
            access_epoch=1,
            registered_origin_id=origin_id,
            issuer=ISSUER,
            subject="sub-primary-1",
            target_origin="https://alpha.epmdemo.xyz",
        )
    ]

    class _ProofOwner:
        def __init__(self):
            self.email = f"{ISSUER}:primary@example.com"

        def verify(self, command, binding):
            return LifecycleProof(
                binding=binding,
                request_hash=command.reference().request_hash,
                expires_at=now[0] + 60_000,
                email_key=self.email,
                assignment_revision=binding.assignment_revision,
            )

    proof_owner = _ProofOwner()

    @contextmanager
    def mutation():
        with immediate_transaction(engine) as conn:
            yield conn

    guard = FileWorkspaceGuard(tmp_path / "workspace.guard")
    lifecycle = SourceLifecycle(
        engine,
        mutation=mutation,
        binding=lambda: current_binding[0],
        clock=lambda: now[0],
        proof_owner=proof_owner,
        workspace_guard=guard,
        active_unit_count=lambda: 0,
    )
    admin_actor = ServiceAuthority(
        deployment_id=dep_id,
        scope=scope,
        service="admin",
        authenticated_channel_ref="admin:test",
    )

    try:
        # 1. Initialize disabled with starter max_members=5
        init_intent = CommandIntent[InitializeDisabled](
            deployment_id=dep_id,
            scope=scope,
            kind="initialize_disabled",
            expected_revision=1,
            access_epoch=1,
            payload=InitializeDisabled(
                binding_id=bind_id,
                policy=AdmittedWorkspacePolicy(
                    policy_id=pol_starter,
                    plan_code="starter",
                    policy_version=1,
                    max_units=10,
                    max_members=5,
                    storage_mode="unmetered_fair_use",
                    usable_bytes=None,
                    subscription_lifecycle="active",
                    subscription_effective_at=NOW_MS,
                    subscription_expires_at=None,
                    policy_revision=1,
                    admission_hash=_h("init-starter"),
                ),
                assignment_id=str(uuid4()),
            ),
        )
        init_res = lifecycle.execute(
            admin_actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="init-1",
                intent=init_intent,
                request_hash=semantic_hash(init_intent),
            ),
            email_key=f"{ISSUER}:primary@example.com",
        )
        assert init_res.result.applied_policy.max_members == 5

        # 2. Claim seeds initial Primary workspace_members row with member_id = operator_id
        claim_intent = CommandIntent[Claim](
            deployment_id=dep_id,
            scope=scope,
            kind="claim",
            expected_revision=1,
            access_epoch=1,
            payload=Claim(
                invitation_id=str(uuid4()),
                verified_identity_ref="id:sub-primary-1",
                readiness_proof_ref="ready:1",
            ),
        )
        lifecycle.execute(
            admin_actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="claim-1",
                intent=claim_intent,
                request_hash=semantic_hash(claim_intent),
            ),
        )
        with engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM main.workspace_members")).mappings().one()
            assert row["member_id"] == op_id
            assert row["role"] == "primary"
            assert row["status"] == "active"
            assert row["subject"] == "sub-primary-1"

        # 3. Enable & seed 2 extra active members (total = 3 > downgrade max_members = 1)
        enable_intent = CommandIntent[Enable](
            deployment_id=dep_id,
            scope=scope,
            kind="enable",
            expected_revision=2,
            access_epoch=1,
            payload=Enable(readiness_proof_ref="ready:1"),
        )
        lifecycle.execute(
            admin_actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="enable-1",
                intent=enable_intent,
                request_hash=semantic_hash(enable_intent),
            ),
        )
        with immediate_transaction(engine) as conn:
            _insert_member(
                conn,
                operator_id=op_id,
                subject="sub-ed-1",
                email="ed1@example.com",
                role="editor",
                invited_by=op_id,
            )
            _insert_member(
                conn,
                operator_id=op_id,
                subject="sub-ed-2",
                email="ed2@example.com",
                role="reader",
                invited_by=op_id,
            )

        # 4. Downgrade to Pilot (max_members=1) succeeds with 3 active members (D13 grandfathering)
        downgrade_intent = CommandIntent[ApplyPolicy](
            deployment_id=dep_id,
            scope=scope,
            kind="apply_policy",
            expected_revision=3,
            access_epoch=1,
            payload=ApplyPolicy(
                binding_id=bind_id,
                resource_generation=1,
                policy_id=pol_pilot,
                plan_code="pilot",
                policy_version=1,
                max_units=None,
                max_members=1,
                storage_mode="unmetered_fair_use",
                usable_bytes=None,
                subscription_lifecycle="active",
                subscription_effective_at=NOW_MS,
                subscription_expires_at=None,
                policy_revision=2,
                admission_hash=_h("apply-pilot"),
            ),
        )
        downgrade_res = lifecycle.execute(
            admin_actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="apply-pilot-1",
                intent=downgrade_intent,
                request_hash=semantic_hash(downgrade_intent),
            ),
        )
        assert downgrade_res.result.applied_policy.max_members == 1

        # 5. Session validation rejects member_session_generation mismatch immediately
        cookie = "A" * 43
        csrf = DestinationIdentity.csrf_token(cookie)
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.access_sessions ("
                    "session_hash, csrf_hash, member_id, member_session_generation, actor_subject, "
                    "handoff_id, generation, access_epoch, issued_at, expires_at, "
                    "managed_valid_until, last_seen_at, revoked_at, session_id, managed_session_id, "
                    "managed_observation_revision, revocation_valid_until, remembered_until, "
                    "remembered, display_label, renewed_from_session_id"
                    ") VALUES ("
                    ":sh, :ch, :mid, 1, 'sub-primary-1', :hid, 1, 1, :now, :exp, :exp, :now, NULL, "
                    ":sid, :msid, 1, :exp, :exp, 0, 'Browser', NULL)"
                ),
                {
                    "sh": _h(cookie),
                    "ch": _h(csrf),
                    "mid": op_id,
                    "hid": str(uuid4()),
                    "now": NOW_MS,
                    "exp": NOW_MS + 3_600_000,
                    "sid": str(uuid4()),
                    "msid": str(uuid4()),
                },
            )
        destination = DestinationIdentity(
            engine,
            clock=lambda: now[0],
            mutation=mutation,
            binding=lambda: current_binding[0],
            signer=object(),
            central_key=object(),
        )
        sessions = SourceSessions(destination)
        authorized, _ = sessions.authorize_with_restore(cookie)
        assert authorized.member_id == op_id
        assert authorized.member_session_generation == 1

        # Increment member.session_generation -> immediate denial without touching access_meta!
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "UPDATE main.workspace_members SET session_generation=2, revision=2 "
                    "WHERE member_id=:mid"
                ),
                {"mid": op_id},
            )
        with pytest.raises(ProviderDenied):
            sessions.authorize_with_restore(cookie)

        # 6. Disable + Rebind marks old Primary removed and creates fresh active Primary member_id
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "UPDATE main.access_meta SET effective_access='disabled', revision=5 WHERE id=1"
                )
            )
        current_binding[0] = current_binding[0].model_copy(
            update={
                "access_epoch": 2,
                "assignment_revision": 2,
                "subject": "sub-primary-new",
            }
        )
        proof_owner.email = f"{ISSUER}:newprimary@example.com"
        rebind_intent = CommandIntent[Rebind](
            deployment_id=dep_id,
            scope=scope,
            kind="rebind",
            expected_revision=5,
            access_epoch=2,
            payload=Rebind(
                assignment_id=str(uuid4()),
                assignment_revision=2,
                verified_identity_hash=_h("rebind-new"),
                expected_session_generation=1,
            ),
        )
        lifecycle.execute(
            admin_actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="rebind-1",
                intent=rebind_intent,
                request_hash=semantic_hash(rebind_intent),
            ),
        )
        with engine.connect() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT member_id, subject, role, status FROM main.workspace_members "
                        "WHERE role='primary' ORDER BY joined_at, member_id"
                    )
                )
                .mappings()
                .all()
            )
            by_sub = {r["subject"]: r for r in rows}
            assert by_sub["sub-primary-1"]["status"] == "removed"
            assert by_sub["sub-primary-new"]["status"] == "active"
            assert by_sub["sub-primary-new"]["member_id"] != op_id

        # Check workspace_audit catches cross-store member_profile_status_mismatch
        ws_root = tmp_path / "biz"
        ws_svc = WorkspaceService(
            LocalConfig(config_path=tmp_path / "biz.json", workspace_path=ws_root),
            application_directory=APP_DIR,
        )
        ws_svc.initialize(in_place=True, assigned_id=UUID(ws_id))
        biz_engine = create_sqlite_engine(ws_svc.paths.database)
        try:
            with immediate_transaction(biz_engine) as conn:
                # Claim removed member is still 'active' in workspace_member_profiles -> audit fails!
                conn.execute(
                    text(
                        "INSERT INTO workspace_member_profiles ("
                        "member_id, display_name, status_label, created_at, updated_at, archived_at"
                        ") VALUES (:mid, 'Old Primary', 'active', '2026-12-29T00:00:00+00:00', "
                        "'2026-12-29T00:00:00+00:00', NULL)"
                    ),
                    {"mid": op_id},
                )
        finally:
            biz_engine.dispose()
        biz_snap = _snapshot_sqlite(ws_svc.paths.database, tmp_path / "snaps" / "biz.sqlite")
        acc_snap = _snapshot_sqlite(access_path, tmp_path / "snaps" / "access.sqlite")
        hosted_checks = audit_hosted_assignment(
            biz_snap, access_db=acc_snap, application_directory=APP_DIR
        )
        access_check = next(c for c in hosted_checks if c.name == "hosted_access_store")
        assert access_check.status == "failed"
        assert access_check.reason == "member_profile_status_mismatch"
    finally:
        engine.dispose()
