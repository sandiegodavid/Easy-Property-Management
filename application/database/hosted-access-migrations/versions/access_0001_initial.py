"""Complete greenfield source access baseline; no identity, policy or session seeds."""

from pathlib import Path
import runpy

from alembic import op
import sqlalchemy as sa

revision = "access_0001_initial"
down_revision = None
branch_labels = None
depends_on = None
TABLES = (
    "access_meta",
    "workspace_members",
    "workspace_member_invites",
    "primary_transfer_requests",
    "access_break_glass_notices",
    "access_sessions",
    "access_receipts",
    "access_audit",
    "usage_state",
    "usage_reservations",
    "draft_leases",
    "source_login_attempts",
    "source_recent_challenges",
    "export_admission_receipts",
    "export_download_grants",
)
helpers = runpy.run_path(str(Path(__file__).resolve().parents[2] / "hosted_ddl.py"))
f = helpers["field"]
c = helpers["choices"]
fk = helpers["foreign"]


def upgrade():
    _meta()
    _team_core()
    _sessions()
    _receipts()
    _usage()
    _attempts()
    _recent_challenges()
    _export_verification()
    _team_custody()
    _guards()


def _meta():
    op.create_table(
        "access_meta",
        f("id", "POSITIVE", primary=True),
        f("deployment_id", "ID"),
        f("operator_id", "ID", unique=True),
        f("workspace_id", "ID", unique=True),
        f("binding_id", "ID"),
        f("resource_generation", "REV"),
        f("claim_assignment_revision", "REV", nullable=True),
        f("issuer", "REF"),
        sa.Column("subject", sa.Text(), nullable=True),
        f("email_key", "EMAIL"),
        f("effective_access", "CODE"),
        f("access_epoch", "REV"),
        f("session_generation", "REV"),
        f("not_before", "TIME"),
        f("effective_policy_id", "ID"),
        f("plan_code", "CODE"),
        f("policy_version", "POSITIVE"),
        f("max_units", "POSITIVE", nullable=True),
        f("max_members", "POSITIVE"),
        f("storage_mode", "CODE"),
        f("usable_bytes", "POSITIVE", nullable=True),
        f("subscription_lifecycle", "CODE"),
        f("subscription_effective_at", "TIME"),
        f("subscription_expires_at", "TIME", nullable=True),
        f("policy_revision", "REV"),
        f("maintenance_operation_id", "ID", nullable=True),
        f("restore_generation", "REV"),
        f("revision", "REV"),
        sa.CheckConstraint("id=1", name="ck_singleton"),
        sa.CheckConstraint(
            "subject IS NULL OR (typeof(subject)='text' AND length(subject) BETWEEN 1 AND 1024)",
            name="ck_subject",
        ),
        c("effective_access", "disabled enabled"),
        c("plan_code", "pilot trial starter growth professional business custom"),
        c("storage_mode", "unmetered_fair_use"),
        c("subscription_lifecycle", "active trial grace expired cancelled"),
        sa.CheckConstraint(
            "storage_mode='unmetered_fair_use' AND usable_bytes IS NULL",
            name="ck_access_storage_mode",
        ),
        sa.CheckConstraint(
            "(plan_code='pilot' AND max_units IS NULL) "
            "OR (plan_code!='pilot' AND max_units IS NOT NULL)",
            name="ck_access_max_units",
        ),
        sa.CheckConstraint(
            "subscription_expires_at IS NULL OR subscription_expires_at>subscription_effective_at",
            name="ck_access_sub_dates",
        ),
        sa.CheckConstraint(
            "effective_access!='enabled' OR (subject IS NOT NULL AND binding_id IS NOT NULL)",
            name="ck_enabled_identity",
        ),
    )


def _team_core():
    op.create_table(
        "workspace_members",
        f("member_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("issuer", "REF"),
        sa.Column("subject", sa.Text(), nullable=False),
        f("email_key", "EMAIL"),
        f("display_name", "NAME"),
        f("role", "CODE"),
        f("status", "CODE"),
        f("session_generation", "REV"),
        f("invited_by_member_id", "ID", nullable=True),
        f("joined_at", "TIME"),
        f("removed_at", "TIME", nullable=True),
        f("removed_by_member_id", "ID", nullable=True),
        f("revision", "REV"),
        fk("invited_by_member_id", "workspace_members.member_id"),
        fk("removed_by_member_id", "workspace_members.member_id"),
        c("role", "primary administrator editor reader"),
        c("status", "active removed"),
        sa.CheckConstraint(
            "typeof(subject)='text' AND length(subject) BETWEEN 1 AND 1024",
            name="ck_member_subject",
        ),
        sa.CheckConstraint(
            "length(trim(display_name)) BETWEEN 1 AND 120 "
            "AND instr(display_name,'@')=0 "
            "AND display_name NOT GLOB '*[' || char(1) || '-' || char(31) || char(127) || '<>]*' "
            "AND instr(display_name,char(0))=0",
            name="ck_member_display_name",
        ),
        sa.CheckConstraint(
            "(status='active' AND removed_at IS NULL) OR "
            "(status='removed' AND removed_at IS NOT NULL AND removed_at>=joined_at)",
            name="ck_member_removed_at",
        ),
        sa.CheckConstraint(
            "status='removed' OR removed_by_member_id IS NULL",
            name="ck_member_removed_by",
        ),
    )
    op.create_index(
        "workspace_members_active_subject",
        "workspace_members",
        ["operator_id", "issuer", "subject"],
        unique=True,
        sqlite_where=sa.text("status='active'"),
    )
    op.create_index(
        "workspace_members_active_email",
        "workspace_members",
        ["operator_id", "email_key"],
        unique=True,
        sqlite_where=sa.text("status='active'"),
    )
    op.create_index(
        "workspace_members_one_active_primary",
        "workspace_members",
        ["operator_id"],
        unique=True,
        sqlite_where=sa.text("role='primary' AND status='active'"),
    )
    op.create_index(
        "workspace_members_operator_status",
        "workspace_members",
        ["operator_id", "status", "member_id"],
    )

    op.create_table(
        "workspace_member_invites",
        f("invite_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("email_key", "EMAIL"),
        f("initial_display_name", "NAME", nullable=True),
        f("role", "CODE"),
        f("token_hash", "HASH", unique=True),
        f("state", "CODE"),
        f("invited_by_member_id", "ID"),
        f("claimed_member_id", "ID", nullable=True),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        f("claimed_at", "TIME", nullable=True),
        f("revoked_at", "TIME", nullable=True),
        f("delivery_mode", "CODE"),
        f("revision", "REV"),
        fk("invited_by_member_id", "workspace_members.member_id"),
        fk("claimed_member_id", "workspace_members.member_id"),
        c("role", "administrator editor reader"),
        c("state", "pending claimed revoked expired"),
        c("delivery_mode", "link_only email_queued email_sent email_failed"),
        sa.CheckConstraint(
            "initial_display_name IS NULL OR ("
            "length(trim(initial_display_name)) BETWEEN 1 AND 120 "
            "AND instr(initial_display_name,'@')=0 "
            "AND initial_display_name NOT GLOB "
            "'*[' || char(1) || '-' || char(31) || char(127) || '<>]*' "
            "AND instr(initial_display_name,char(0))=0)",
            name="ck_invite_display_name",
        ),
        sa.CheckConstraint("expires_at>created_at", name="ck_invite_expiry"),
        sa.CheckConstraint(
            "(state='claimed' AND claimed_member_id IS NOT NULL AND claimed_at IS NOT NULL "
            "AND claimed_at>=created_at AND claimed_at<expires_at) OR "
            "(state!='claimed' AND claimed_member_id IS NULL AND claimed_at IS NULL)",
            name="ck_invite_claimed",
        ),
        sa.CheckConstraint(
            "(state='revoked' AND revoked_at IS NOT NULL AND revoked_at>=created_at) OR "
            "(state!='revoked' AND revoked_at IS NULL)",
            name="ck_invite_revoked",
        ),
    )
    op.create_index(
        "workspace_member_invites_pending_email",
        "workspace_member_invites",
        ["operator_id", "email_key"],
        unique=True,
        sqlite_where=sa.text("state='pending'"),
    )
    op.create_index(
        "workspace_member_invites_operator_state",
        "workspace_member_invites",
        ["operator_id", "state", "expires_at"],
    )


def _sessions():
    op.create_table(
        "access_sessions",
        f("session_hash", "HASH", primary=True),
        f("csrf_hash", "HASH"),
        f("member_id", "ID"),
        f("member_session_generation", "REV"),
        sa.Column("actor_subject", sa.Text(), nullable=False),
        f("handoff_id", "ID", unique=True),
        f("generation", "REV"),
        f("access_epoch", "REV"),
        f("issued_at", "TIME"),
        f("expires_at", "TIME"),
        f("managed_valid_until", "TIME"),
        f("last_seen_at", "TIME"),
        f("revoked_at", "TIME", nullable=True),
        f("session_id", "ID", unique=True),
        f("managed_session_id", "ID"),
        f("managed_observation_revision", "REV"),
        f("revocation_valid_until", "TIME"),
        f("remembered_until", "TIME"),
        f("remembered", "BOOLEAN", default=0),
        f("display_label", "NAME"),
        f("renewed_from_session_id", "ID", nullable=True, unique=True),
        fk("member_id", "workspace_members.member_id"),
        fk("renewed_from_session_id", "access_sessions.session_id"),
        sa.CheckConstraint(
            "typeof(actor_subject)='text' AND length(actor_subject) BETWEEN 1 AND 1024",
            name="ck_actor_subject",
        ),
        sa.CheckConstraint(
            "issued_at<remembered_until AND remembered_until-issued_at<=2592000000 "
            "AND issued_at<expires_at AND expires_at<=remembered_until "
            "AND expires_at<=managed_valid_until AND issued_at<revocation_valid_until "
            "AND revocation_valid_until<=managed_valid_until",
            name="ck_session_lifetime",
        ),
        sa.CheckConstraint("last_seen_at>=issued_at", name="ck_last_seen"),
        sa.CheckConstraint("revoked_at IS NULL OR revoked_at>=issued_at", name="ck_revoked"),
        sa.CheckConstraint(
            "renewed_from_session_id IS NULL OR renewed_from_session_id!=session_id",
            name="ck_not_self_renewal",
        ),
        sa.CheckConstraint(
            "display_label NOT GLOB '*[' || char(1) || '-' || char(31) || char(127) || '<>]*' "
            "AND instr(display_label,char(0))=0",
            name="ck_safe_label",
        ),
    )
    op.create_index(
        "access_sessions_live", "access_sessions", ["generation", "revoked_at", "expires_at"]
    )
    op.create_index("access_sessions_expiry", "access_sessions", ["expires_at"])
    op.create_index("access_sessions_managed", "access_sessions", ["managed_session_id"])
    op.create_index(
        "access_sessions_member",
        "access_sessions",
        ["member_id", "member_session_generation", "revoked_at", "expires_at"],
    )
    op.create_table(
        "draft_leases",
        f("record_id", "ID", primary=True),
        f("session_hash", "HASH"),
        f("lease_token_hash", "HASH", unique=True),
        f("access_epoch", "REV"),
        f("restore_generation", "REV"),
        f("expires_at", "TIME"),
        f("renewed_at", "TIME"),
        sa.CheckConstraint("expires_at>renewed_at", name="ck_lease_lifetime"),
    )
    op.create_index("draft_leases_expiry", "draft_leases", ["expires_at"])
    op.create_index("draft_leases_session", "draft_leases", ["session_hash"])


def _receipts():
    op.create_table(
        "access_receipts",
        f("operation_id", "ID", primary=True),
        f("idempotency_key", "KEY", nullable=True),
        f("request_hash", "HASH"),
        f("kind", "CODE"),
        f("access_epoch", "REV"),
        f("source_revision", "REV"),
        f("result_json", "JSON"),
        f("recorded_at", "TIME"),
        sa.UniqueConstraint("kind", "idempotency_key"),
        c(
            "kind",
            "initialize_binding enable disable revoke_sessions rebind claim "
            "maintenance_fence drain restore_binding apply_policy "
            "issue_session refresh_session revoke_session "
            "create_member_invite revoke_member_invite claim_member_invite "
            "change_member_role remove_member revoke_member_sessions "
            "initiate_primary_transfer cancel_primary_transfer decline_primary_transfer "
            "complete_primary_transfer stage_break_glass_notice "
            "veto_break_glass_transfer break_glass_primary_transfer",
        ),
    )
    op.create_table(
        "access_audit",
        f("audit_id", "ID", primary=True),
        f("operation_id", "ID", nullable=True),
        f("action", "CODE"),
        f("actor_ref", "REF"),
        f("recorded_at", "TIME"),
        f("safe_facts_json", "AUDIT_JSON"),
        fk("operation_id", "access_receipts.operation_id"),
    )
    op.create_index("access_audit_operation", "access_audit", ["operation_id"])
    op.create_index("access_audit_recorded", "access_audit", ["recorded_at", "audit_id"])


def _usage():
    op.create_table(
        "usage_state",
        f("id", "POSITIVE", primary=True),
        f("restored_units", "COUNT", nullable=True),
        f("restored_units_at", "TIME", nullable=True),
        f("overage_since", "TIME", nullable=True),
        sa.CheckConstraint(
            "(restored_units IS NULL) = (restored_units_at IS NULL) "
            "AND (overage_since IS NULL OR (restored_units_at IS NOT NULL "
            "AND overage_since <= restored_units_at))",
            name="ck_restored_units",
        ),
        f("business_revision", "REF"),
        f("committed_db_bytes", "COUNT"),
        f("retained_file_bytes", "COUNT"),
        f("observed_at", "TIME"),
        f("measurement_version", "REF"),
        f("revision", "REV"),
        sa.CheckConstraint("id=1", name="ck_singleton"),
    )
    op.create_table(
        "usage_reservations",
        f("reservation_id", "ID", primary=True),
        f("operation_id", "ID", unique=True),
        f("request_hash", "HASH"),
        f("reserved_bytes", "POSITIVE"),
        f("purpose", "CODE"),
        f("source_epoch", "REV"),
        f("state", "CODE"),
        f("created_at", "TIME"),
        f("updated_at", "TIME"),
        f("result_revision", "REF", nullable=True),
        c("state", "held committed released unknown"),
        sa.CheckConstraint("updated_at>=created_at", name="ck_reservation_time"),
    )
    op.create_index(
        "usage_reservations_state", "usage_reservations", ["state", "created_at", "reservation_id"]
    )


def _attempts():
    op.create_table(
        "source_login_attempts",
        f("attempt_id", "ID", primary=True),
        f("browser_challenge_hash", "HASH", unique=True),
        f("access_epoch", "REV"),
        f("resource_generation", "REV"),
        f("return_path", "TEXT"),
        f("remembered", "BOOLEAN"),
        f("renewal_session_id", "ID", nullable=True),
        f("invite_id", "ID", nullable=True),
        f("state", "CODE"),
        f("handoff_id", "ID", nullable=True, unique=True),
        f("continuation_id", "ID", nullable=True),
        f("binding_assertion_hash", "HASH", nullable=True),
        f("binding_expires_at", "TIME", nullable=True),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        f("revision", "REV"),
        fk("renewal_session_id", "access_sessions.session_id"),
        fk("invite_id", "workspace_member_invites.invite_id"),
        c("state", "pending redeeming completed expired"),
        sa.CheckConstraint(
            "expires_at>created_at AND expires_at-created_at<=900000",
            name="ck_attempt_lifetime",
        ),
        sa.CheckConstraint(
            "(binding_assertion_hash IS NULL AND binding_expires_at IS NULL) OR "
            "(binding_assertion_hash IS NOT NULL AND binding_expires_at IS NOT NULL "
            "AND continuation_id IS NOT NULL AND binding_expires_at>created_at "
            "AND binding_expires_at<=expires_at)",
            name="ck_attempt_binding",
        ),
        sa.CheckConstraint(
            "state NOT IN ('redeeming','completed') OR (handoff_id IS NOT NULL AND "
            "(continuation_id IS NULL OR binding_assertion_hash IS NOT NULL))",
            name="ck_attempt_redemption",
        ),
        sa.CheckConstraint(
            "substr(return_path,1,1)='/' AND instr(return_path,'//')=0 "
            "AND instr(return_path,char(92))=0 AND instr(return_path,'?')=0 "
            "AND instr(return_path,'#')=0",
            name="ck_relative_return_path",
        ),
    )
    op.create_index(
        "source_login_attempts_state",
        "source_login_attempts",
        ["state", "expires_at", "attempt_id"],
    )
    op.create_index(
        "source_login_attempts_continuation", "source_login_attempts", ["continuation_id"]
    )
    op.create_index(
        "source_login_attempts_renewal", "source_login_attempts", ["renewal_session_id"]
    )
    op.create_index("source_login_attempts_invite", "source_login_attempts", ["invite_id"])


def _recent_challenges():
    op.create_table(
        "source_recent_challenges",
        f("challenge_id", "ID", primary=True),
        f("session_id", "ID"),
        f("request_hash", "HASH"),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        f("consumed_at", "TIME", nullable=True),
        fk("session_id", "access_sessions.session_id"),
        sa.CheckConstraint(
            "expires_at>created_at AND expires_at-created_at<=300000", name="ck_recent_lifetime"
        ),
        sa.CheckConstraint(
            "consumed_at IS NULL OR (created_at<=consumed_at AND consumed_at<expires_at)",
            name="ck_recent_consumption",
        ),
    )
    op.create_index("source_recent_challenges_expiry", "source_recent_challenges", ["expires_at"])
    op.create_index(
        "source_recent_challenges_session", "source_recent_challenges", ["session_id", "expires_at"]
    )


def _export_verification():
    op.create_table(
        "export_admission_receipts",
        f("receipt_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("workspace_generation", "REV"),
        f("member_id", "ID"),
        f("session_id", "ID"),
        f("access_epoch", "REV"),
        f("session_generation", "REV"),
        f("member_session_generation", "REV"),
        f("challenge_id", "ID", unique=True),
        f("request_key_fingerprint", "HASH"),
        f("selection_digest", "HASH"),
        f("accepted_version", "REF"),
        f("verified_at", "TIME"),
        f("expires_at", "TIME"),
        f("revoked_at", "TIME", nullable=True),
        fk("member_id", "workspace_members.member_id"),
        fk("session_id", "access_sessions.session_id"),
        fk("challenge_id", "source_recent_challenges.challenge_id"),
        sa.CheckConstraint(
            "expires_at>verified_at AND expires_at-verified_at<=300000",
            name="ck_export_receipt_lifetime",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at>=verified_at",
            name="ck_export_receipt_revoked",
        ),
    )
    op.create_index(
        "export_admission_receipts_active_key",
        "export_admission_receipts",
        ["operator_id", "workspace_generation", "member_id", "request_key_fingerprint"],
        unique=True,
        sqlite_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index(
        "export_admission_receipts_expiry",
        "export_admission_receipts",
        ["expires_at"],
    )
    op.create_index(
        "export_admission_receipts_member",
        "export_admission_receipts",
        ["operator_id", "member_id", "session_id"],
    )

    op.create_table(
        "export_download_grants",
        f("grant_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("workspace_generation", "REV"),
        f("operation_id", "ID", nullable=True),
        f("receipt_id", "ID", nullable=True),
        f("challenge_id", "ID", unique=True),
        f("member_id", "ID"),
        f("session_id", "ID"),
        f("access_epoch", "REV"),
        f("session_generation", "REV"),
        f("member_session_generation", "REV"),
        f("verified_at", "TIME"),
        f("expires_at", "TIME"),
        f("revoked_at", "TIME", nullable=True),
        fk("receipt_id", "export_admission_receipts.receipt_id"),
        fk("challenge_id", "source_recent_challenges.challenge_id"),
        fk("member_id", "workspace_members.member_id"),
        fk("session_id", "access_sessions.session_id"),
        sa.CheckConstraint(
            "expires_at>verified_at AND expires_at-verified_at<=300000",
            name="ck_export_grant_lifetime",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at>=verified_at",
            name="ck_export_grant_revoked",
        ),
        sa.CheckConstraint(
            "operation_id IS NOT NULL OR receipt_id IS NOT NULL",
            name="ck_export_grant_binding",
        ),
    )
    op.create_index(
        "export_download_grants_lookup",
        "export_download_grants",
        ["operator_id", "operation_id", "member_id", "session_id", "expires_at"],
    )
    op.create_index(
        "export_download_grants_receipt",
        "export_download_grants",
        ["receipt_id"],
    )
    op.create_index(
        "export_download_grants_expiry",
        "export_download_grants",
        ["expires_at"],
    )


def _team_custody():
    op.create_table(
        "primary_transfer_requests",
        f("transfer_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("from_member_id", "ID"),
        f("to_member_id", "ID"),
        f("state", "CODE"),
        f("initiated_challenge_id", "ID"),
        f("accepted_challenge_id", "ID", nullable=True),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        f("resolved_at", "TIME", nullable=True),
        f("revision", "REV"),
        fk("from_member_id", "workspace_members.member_id"),
        fk("to_member_id", "workspace_members.member_id"),
        fk("initiated_challenge_id", "source_recent_challenges.challenge_id"),
        fk("accepted_challenge_id", "source_recent_challenges.challenge_id"),
        c("state", "pending completed cancelled declined expired"),
        sa.CheckConstraint("from_member_id!=to_member_id", name="ck_transfer_distinct"),
        sa.CheckConstraint("expires_at>created_at", name="ck_transfer_expiry"),
        sa.CheckConstraint(
            "(state='completed' AND accepted_challenge_id IS NOT NULL) OR "
            "(state!='completed' AND accepted_challenge_id IS NULL)",
            name="ck_transfer_accepted",
        ),
        sa.CheckConstraint(
            "(state='pending' AND resolved_at IS NULL) OR "
            "(state!='pending' AND resolved_at IS NOT NULL AND resolved_at>=created_at)",
            name="ck_transfer_resolved",
        ),
    )
    op.create_index(
        "primary_transfer_requests_one_pending",
        "primary_transfer_requests",
        ["operator_id"],
        unique=True,
        sqlite_where=sa.text("state='pending'"),
    )
    op.create_index(
        "primary_transfer_requests_operator_state",
        "primary_transfer_requests",
        ["operator_id", "state", "expires_at"],
    )
    op.create_index(
        "primary_transfer_requests_initiated_challenge",
        "primary_transfer_requests",
        ["initiated_challenge_id"],
    )
    op.create_index(
        "primary_transfer_requests_accepted_challenge",
        "primary_transfer_requests",
        ["accepted_challenge_id"],
    )

    op.create_table(
        "access_break_glass_notices",
        f("break_glass_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("target_kind", "CODE"),
        f("target_member_id", "ID", nullable=True),
        f("cooldown_ends_at", "TIME"),
        f("state", "CODE"),
        f("veto_challenge_id", "ID", nullable=True),
        f("created_at", "TIME"),
        f("resolved_at", "TIME", nullable=True),
        f("revision", "REV"),
        fk("target_member_id", "workspace_members.member_id"),
        fk("veto_challenge_id", "source_recent_challenges.challenge_id"),
        c("target_kind", "promote_admin rebind_email"),
        c("state", "cooldown_pending vetoed executed cancelled"),
        sa.CheckConstraint(
            "(target_kind='promote_admin' AND target_member_id IS NOT NULL) OR "
            "(target_kind='rebind_email' AND target_member_id IS NULL)",
            name="ck_bg_notice_target",
        ),
        sa.CheckConstraint(
            "(state='vetoed' AND veto_challenge_id IS NOT NULL) OR "
            "(state!='vetoed' AND veto_challenge_id IS NULL)",
            name="ck_bg_notice_veto",
        ),
        sa.CheckConstraint(
            "(state='cooldown_pending' AND resolved_at IS NULL) OR "
            "(state!='cooldown_pending' AND resolved_at IS NOT NULL AND resolved_at>=created_at)",
            name="ck_bg_notice_resolved",
        ),
        sa.CheckConstraint("cooldown_ends_at>=created_at", name="ck_bg_notice_cooldown"),
    )
    op.create_index(
        "access_break_glass_notices_one_pending",
        "access_break_glass_notices",
        ["operator_id"],
        unique=True,
        sqlite_where=sa.text("state='cooldown_pending'"),
    )
    op.create_index(
        "access_break_glass_notices_operator_state",
        "access_break_glass_notices",
        ["operator_id", "state", "cooldown_ends_at"],
    )
    op.create_index(
        "access_break_glass_notices_veto_challenge",
        "access_break_glass_notices",
        ["veto_challenge_id"],
    )


def _guards():
    helpers["immutable"](op, "access_receipts")
    helpers["immutable"](op, "access_audit")
    helpers["immutable"](
        op,
        "workspace_members",
        "member_id operator_id issuer subject email_key joined_at invited_by_member_id",
        retain=True,
    )
    op.execute(
        "CREATE TRIGGER workspace_members_lifecycle "
        "BEFORE UPDATE ON workspace_members "
        "WHEN OLD.status='removed' "
        "OR NEW.revision!=OLD.revision+1 "
        "OR NEW.session_generation<OLD.session_generation "
        "BEGIN SELECT RAISE(ABORT, 'invalid workspace member transition'); END"
    )
    helpers["immutable"](
        op,
        "workspace_member_invites",
        "invite_id operator_id email_key role token_hash "
        "invited_by_member_id created_at expires_at",
        retain=True,
    )
    op.execute(
        "CREATE TRIGGER workspace_member_invites_terminal "
        "BEFORE UPDATE ON workspace_member_invites "
        "WHEN OLD.state IN ('claimed','revoked','expired') OR NEW.revision!=OLD.revision+1 "
        "BEGIN SELECT RAISE(ABORT, 'terminal member invite'); END"
    )
    helpers["immutable"](
        op,
        "primary_transfer_requests",
        "transfer_id operator_id from_member_id to_member_id initiated_challenge_id "
        "created_at expires_at",
        retain=True,
    )
    op.execute(
        "CREATE TRIGGER primary_transfer_requests_terminal "
        "BEFORE UPDATE ON primary_transfer_requests "
        "WHEN OLD.state IN ('completed','cancelled','declined','expired') "
        "OR NEW.revision!=OLD.revision+1 "
        "BEGIN SELECT RAISE(ABORT, 'terminal primary transfer request'); END"
    )
    helpers["immutable"](
        op,
        "access_break_glass_notices",
        "break_glass_id operator_id target_kind target_member_id cooldown_ends_at created_at",
        retain=True,
    )
    op.execute(
        "CREATE TRIGGER access_break_glass_notices_terminal "
        "BEFORE UPDATE ON access_break_glass_notices "
        "WHEN OLD.state IN ('vetoed','executed','cancelled') OR NEW.revision!=OLD.revision+1 "
        "BEGIN SELECT RAISE(ABORT, 'terminal break-glass notice'); END"
    )
    helpers["immutable"](
        op,
        "access_sessions",
        "session_hash csrf_hash member_id member_session_generation actor_subject handoff_id "
        "generation access_epoch issued_at expires_at managed_valid_until session_id "
        "managed_session_id remembered_until remembered display_label renewed_from_session_id",
        retain=False,
    )
    helpers["immutable"](
        op,
        "source_login_attempts",
        "attempt_id browser_challenge_hash access_epoch resource_generation return_path "
        "remembered renewal_session_id invite_id created_at expires_at",
        retain=False,
    )
    helpers["immutable"](
        op,
        "source_recent_challenges",
        "challenge_id session_id request_hash created_at expires_at",
        retain=False,
    )
    op.execute(
        "CREATE TRIGGER source_recent_challenges_single_use "
        "BEFORE UPDATE ON source_recent_challenges "
        "WHEN OLD.consumed_at IS NOT NULL AND NEW.consumed_at IS NOT OLD.consumed_at "
        "BEGIN SELECT RAISE(ABORT, 'recent authentication is single use'); END"
    )
    helpers["immutable"](
        op,
        "export_admission_receipts",
        "receipt_id operator_id workspace_generation member_id session_id access_epoch "
        "session_generation member_session_generation challenge_id request_key_fingerprint "
        "selection_digest accepted_version verified_at expires_at",
        retain=False,
    )
    op.execute(
        "CREATE TRIGGER export_admission_receipts_revocation_once "
        "BEFORE UPDATE ON export_admission_receipts "
        "WHEN OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NOT OLD.revoked_at "
        "BEGIN SELECT RAISE(ABORT, 'export admission receipt revocation is final'); END"
    )
    helpers["immutable"](
        op,
        "export_download_grants",
        "grant_id operator_id workspace_generation receipt_id challenge_id member_id session_id "
        "access_epoch session_generation member_session_generation verified_at expires_at",
        retain=False,
    )
    op.execute(
        "CREATE TRIGGER export_download_grants_transitions "
        "BEFORE UPDATE ON export_download_grants "
        "WHEN (OLD.operation_id IS NOT NULL AND NEW.operation_id IS NOT OLD.operation_id) "
        "OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NOT OLD.revoked_at) "
        "BEGIN SELECT RAISE(ABORT, 'invalid export download grant transition'); END"
    )
    op.execute(
        "CREATE TRIGGER access_meta_initial_disabled BEFORE INSERT ON access_meta "
        "WHEN NEW.effective_access!='disabled' OR NEW.subject IS NOT NULL "
        "BEGIN SELECT RAISE(ABORT, 'new source must be disabled and unbound'); END"
    )


def downgrade():
    raise RuntimeError("Greenfield hosted stores do not support downgrade.")
