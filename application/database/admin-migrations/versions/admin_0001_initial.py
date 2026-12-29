"Complete Pilot 0 main-Admin structural baseline; no access or operator seed."

from pathlib import Path
import runpy

from alembic import op
import sqlalchemy as sa

revision = "admin_0001_initial"
down_revision = None
branch_labels = None
depends_on = None
TABLES = (
    "admission_attempts",
    "capacity_refresh_requests",
    "invitation_outbox",
    "provisioning_receipts",
    "provisioning_jobs",
    "control_meta",
    "workspace_policies",
    "workspace_subscriptions",
    "capacity_profiles",
    "capacity_snapshots",
    "capacity_commitments",
    "qualified_releases",
    "component_deployments",
    "operators",
    "workspace_member_routing",
    "break_glass_primary_transfers",
    "invitations",
    "admin_principals",
    "admin_sessions",
    "login_handoffs",
    "login_attempts",
    "email_continuations",
    "managed_identity_sessions",
    "identity_commands",
    "identity_mail_reservations",
    "operations",
    "operation_events",
    "admin_audit",
    "operator_source_observations",
    "workspace_recovery_status",
)

helpers = runpy.run_path(str(Path(__file__).resolve().parents[2] / "hosted_ddl.py"))
f = helpers["field"]
c = helpers["choices"]
fk = helpers["foreign"]


def upgrade():
    _registry()
    _capacity()
    _assignments()
    _mail_reservations()
    _identity_flows()
    _identity()
    _identity_guards()
    _operations()
    _team_routing()
    _guards()
    _automation()


def _registry():
    op.create_table(
        "control_meta",
        f("id", "POSITIVE", primary=True),
        f("deployment_id", "ID", unique=True),
        f("public_base_domain", "DOMAIN"),
        f("login_origin", "ORIGIN"),
        f("registry_generation", "REV"),
        f("created_at", "TIME"),
        sa.CheckConstraint("id=1", name="ck_singleton"),
    )
    op.create_table(
        "workspace_policies",
        f("policy_id", "ID", primary=True),
        f("plan_code", "CODE"),
        f("policy_version", "POSITIVE"),
        f("max_units", "POSITIVE", nullable=True),
        f("max_members", "POSITIVE"),
        f("storage_mode", "CODE"),
        f("usable_bytes", "POSITIVE", nullable=True),
        f("backup_interval_seconds", "POSITIVE"),
        f("retained_nightly_points", "POSITIVE"),
        f("keep_warm", "BOOLEAN"),
        f("is_test_only", "BOOLEAN"),
        f("created_at", "TIME"),
        c("plan_code", "pilot trial starter growth professional business custom"),
        c("storage_mode", "unmetered_fair_use"),
        sa.CheckConstraint(
            "storage_mode='unmetered_fair_use' AND usable_bytes IS NULL",
            name="ck_policy_storage_mode",
        ),
        sa.CheckConstraint(
            "(plan_code='pilot' AND max_units IS NULL) "
            "OR (plan_code!='pilot' AND max_units IS NOT NULL)",
            name="ck_policy_max_units",
        ),
        sa.UniqueConstraint("plan_code", "policy_version"),
    )
    op.create_table(
        "qualified_releases",
        f("release_id", "ID", primary=True),
        f("component", "CODE"),
        f("artifact_kind", "CODE"),
        f("artifact_digest", "HASH"),
        f("artifact_ref", "REF"),
        f("compatibility_manifest_ref", "REF"),
        f("compatibility_manifest_sha256", "HASH"),
        *(
            f(name + "_schema_revision", "REF", nullable=True)
            for name in ("business", "access", "admin", "admin_recovery", "inventory", "recovery")
        ),
        f("qualification_ref", "REF"),
        f("state", "CODE"),
        f("qualified_at", "TIME"),
        f("revision", "REV"),
        c("component", "admin operator tenant owner"),
        c("artifact_kind", "oci_image web_bundle"),
        c("state", "qualified withdrawn"),
        sa.UniqueConstraint("component", "artifact_digest"),
        sa.UniqueConstraint("release_id", "component"),
        sa.CheckConstraint("inventory_schema_revision IS NULL", name="ck_agent_not_portal"),
        sa.CheckConstraint(
            (
                "(component='admin' AND artifact_kind='oci_image' AND "
                "admin_schema_revision IS NOT NULL AND admin_recovery_schema_revision "
                "IS NOT NULL AND business_schema_revision IS NULL AND "
                "access_schema_revision IS NULL AND recovery_schema_revision IS NULL) "
                "OR (component='operator' AND artifact_kind='oci_image' AND "
                "business_schema_revision IS NOT NULL AND access_schema_revision IS "
                "NOT NULL AND recovery_schema_revision IS NOT NULL AND "
                "admin_schema_revision IS NULL AND admin_recovery_schema_revision IS "
                "NULL) OR (component IN ('tenant','owner') AND "
                "artifact_kind='web_bundle' AND business_schema_revision IS NULL AND "
                "access_schema_revision IS NULL AND recovery_schema_revision IS NULL "
                "AND admin_schema_revision IS NULL AND admin_recovery_schema_revision "
                "IS NULL)"
            ),
            name="ck_release_ownership",
        ),
    )
    op.create_table(
        "operators",
        f("operator_id", "ID", primary=True),
        f("workspace_id", "ID", unique=True),
        f("display_name", "NAME"),
        f("invited_email", "EMAIL"),
        f("email_key", "EMAIL", unique=True),
        f("workspace_slug", "SLUG", unique=True),
        f("issuer", "REF"),
        f("subject", "TEXT", nullable=True),
        f("desired_policy_id", "ID"),
        f("desired_access", "CODE"),
        f("setup_state", "CODE"),
        f("support_contact", "EMAIL"),
        f("access_epoch", "REV"),
        f("revision", "REV"),
        f("created_at", "TIME"),
        f("updated_at", "TIME"),
        f("retired_at", "TIME", nullable=True),
        fk("desired_policy_id", "workspace_policies.policy_id"),
        sa.UniqueConstraint("operator_id", "workspace_id"),
        c("desired_access", "enabled disabled retired"),
        c("setup_state", "pending preparing ready_for_claim active needs_attention retired"),
        sa.CheckConstraint("updated_at>=created_at", name="ck_update_time"),
        sa.CheckConstraint("retired_at IS NULL OR retired_at>=created_at", name="ck_retire_time"),
        sa.CheckConstraint(
            "setup_state!='active' OR subject IS NOT NULL", name="ck_active_subject"
        ),
        sa.CheckConstraint(
            ("setup_state!='retired' OR (retired_at IS NOT NULL AND desired_access='retired')"),
            name="ck_retired",
        ),
        sa.CheckConstraint(
            (
                "workspace_slug NOT IN "
                "('admin','login','api','www','mail','static','assets','support','statu"
                "s')"
            ),
            name="ck_reserved_slug",
        ),
    )
    op.create_index(
        "operators_subject",
        "operators",
        ["issuer", "subject"],
        unique=True,
        sqlite_where=sa.text("subject IS NOT NULL"),
    )
    op.create_index("operators_setup", "operators", ["setup_state", "operator_id"])
    op.create_index("operators_access", "operators", ["desired_access", "operator_id"])


def _capacity():
    op.create_table(
        "capacity_profiles",
        f("profile_ref", "REF"),
        f("profile_revision", "REV"),
        f("measurement_sha256", "HASH"),
        f("source_sha256", "HASH"),
        f("runtime_policy_sha256", "HASH"),
        f("maximum_observation_age_ms", "POSITIVE"),
        f("shared_reserve_json", "JSON"),
        f("recovery_reserve_json", "JSON"),
        f("free_budget_json", "JSON"),
        f("created_at", "TIME"),
        sa.PrimaryKeyConstraint("profile_ref", "profile_revision"),
    )
    op.create_table(
        "capacity_snapshots",
        f("id", "POSITIVE", primary=True),
        f("snapshot_revision", "REV"),
        f("profile_ref", "REF"),
        f("profile_revision", "REV"),
        f("observed_at", "TIME"),
        f("complete", "BOOLEAN"),
        f("total_json", "JSON"),
        f("available_json", "JSON"),
        f("shared_observed_json", "JSON"),
        fk(
            "profile_ref profile_revision",
            "capacity_profiles.profile_ref capacity_profiles.profile_revision",
        ),
        sa.CheckConstraint("id=1", name="ck_capacity_snapshot_singleton"),
    )
    op.create_index(
        "capacity_snapshots_profile", "capacity_snapshots", ["profile_ref", "profile_revision"]
    )
    op.create_table(
        "capacity_commitments",
        f("operator_id", "ID", primary=True),
        f("workspace_id", "ID", unique=True),
        f("state", "CODE"),
        f("reserved_json", "JSON"),
        f("observed_json", "JSON"),
        f("updated_at", "TIME"),
        f("revision", "REV"),
        fk("operator_id workspace_id", "operators.operator_id operators.workspace_id"),
        c("state", "pending active retained unknown cleanup_pending"),
    )
    op.create_index("capacity_commitments_state", "capacity_commitments", ["state", "operator_id"])
    op.create_index(
        "capacity_commitments_pair", "capacity_commitments", ["operator_id", "workspace_id"]
    )


def _assignments():
    op.create_table(
        "component_deployments",
        f("component_deployment_id", "ID", primary=True),
        f("deployment_id", "ID"),
        f("component", "CODE"),
        f("scope_kind", "CODE"),
        f("operator_id", "ID", nullable=True),
        f("workspace_id", "ID", nullable=True),
        f("desired_release_id", "ID"),
        f("observed_release_id", "ID", nullable=True),
        f("operation_id", "ID", nullable=True),
        f("state", "CODE"),
        f("observation_ref", "REF", nullable=True),
        f("observed_at", "TIME", nullable=True),
        f("revision", "REV"),
        c("component", "admin operator tenant owner"),
        c("scope_kind", "deployment workspace"),
        c("state", "pending applying applied needs_attention unknown"),
        fk("deployment_id", "control_meta.deployment_id"),
        fk("operator_id workspace_id", "operators.operator_id operators.workspace_id"),
        fk(
            "desired_release_id component",
            "qualified_releases.release_id qualified_releases.component",
        ),
        fk(
            "observed_release_id component",
            "qualified_releases.release_id qualified_releases.component",
        ),
        fk("operation_id", "operations.operation_id"),
        sa.CheckConstraint(
            (
                "(component='operator' AND scope_kind='workspace' AND operator_id IS "
                "NOT NULL AND workspace_id IS NOT NULL) OR (component IN "
                "('admin','tenant','owner') AND scope_kind='deployment' AND "
                "operator_id IS NULL AND workspace_id IS NULL)"
            ),
            name="ck_assignment_scope",
        ),
        sa.CheckConstraint(
            (
                "state!='applied' OR (observed_release_id IS NOT NULL AND "
                "desired_release_id=observed_release_id AND observation_ref IS NOT "
                "NULL AND observed_at IS NOT NULL)"
            ),
            name="ck_applied",
        ),
    )
    op.create_index(
        "component_deployments_shared",
        "component_deployments",
        ["deployment_id", "component"],
        unique=True,
        sqlite_where=sa.text("scope_kind='deployment'"),
    )
    op.create_index(
        "component_deployments_workspace",
        "component_deployments",
        ["deployment_id", "component", "workspace_id"],
        unique=True,
        sqlite_where=sa.text("scope_kind='workspace'"),
    )
    op.create_index(
        "component_deployments_state",
        "component_deployments",
        ["state", "component", "component_deployment_id"],
    )


def _identity():
    op.create_table(
        "invitations",
        f("invitation_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("token_hash", "HASH", unique=True),
        f("email_key", "EMAIL"),
        f("assignment_revision", "REV"),
        f("access_epoch", "REV"),
        f("state", "CODE"),
        f("expires_at", "TIME"),
        f("claimed_at", "TIME", nullable=True),
        f("claimed_issuer", "REF", nullable=True),
        f("claimed_subject", "TEXT", nullable=True),
        f("delivery_attempts", "COUNT", default=0),
        f("last_delivery_code", "CODE", nullable=True),
        f("created_at", "TIME"),
        f("revision", "REV"),
        fk("operator_id", "operators.operator_id"),
        c("state", "pending_delivery sent claimed revoked expired"),
        sa.CheckConstraint("expires_at>created_at", name="ck_expiry"),
        sa.CheckConstraint(
            (
                "(claimed_at IS NULL AND claimed_issuer IS NULL AND claimed_subject IS "
                "NULL AND state!='claimed') OR (claimed_at IS NOT NULL AND "
                "claimed_issuer IS NOT NULL AND claimed_subject IS NOT NULL AND "
                "claimed_at>=created_at AND claimed_at<expires_at AND state='claimed')"
            ),
            name="ck_claim_identity",
        ),
    )
    op.create_index(
        "invitations_live",
        "invitations",
        ["operator_id"],
        unique=True,
        sqlite_where=sa.text("state IN ('pending_delivery','sent')"),
    )
    op.create_index("invitations_operator", "invitations", ["operator_id", "state", "expires_at"])
    op.create_table(
        "admin_principals",
        f("principal_id", "ID", primary=True),
        f("issuer", "REF"),
        f("subject", "TEXT"),
        f("enabled", "BOOLEAN", default=0),
        f("session_generation", "REV"),
        f("revision", "REV"),
        f("created_at", "TIME"),
        sa.UniqueConstraint("issuer", "subject"),
    )
    op.create_table(
        "admin_sessions",
        f("session_hash", "HASH", primary=True),
        f("principal_id", "ID"),
        f("csrf_hash", "HASH"),
        f("generation", "REV"),
        f("authenticated_at", "TIME"),
        f("mfa_verified_at", "TIME"),
        f("expires_at", "TIME"),
        f("last_seen_at", "TIME"),
        f("revoked_at", "TIME", nullable=True),
        f("managed_session_id", "ID"),
        f("managed_valid_until", "TIME"),
        f("revocation_valid_until", "TIME"),
        fk("managed_session_id", "managed_identity_sessions.managed_session_id"),
        sa.CheckConstraint(
            "authenticated_at<=mfa_verified_at AND last_seen_at>=mfa_verified_at "
            "AND (revoked_at IS NULL OR revoked_at>=mfa_verified_at) "
            "AND expires_at<=managed_valid_until AND mfa_verified_at<revocation_valid_until "
            "AND revocation_valid_until<=managed_valid_until",
            name="ck_managed_deadlines",
        ),
        fk("principal_id", "admin_principals.principal_id"),
        sa.CheckConstraint(
            (
                "expires_at>authenticated_at AND expires_at-authenticated_at<=28800000 "
                "AND mfa_verified_at<expires_at AND "
                "last_seen_at>=authenticated_at AND (revoked_at IS NULL OR "
                "revoked_at>=authenticated_at)"
            ),
            name="ck_session_times",
        ),
    )
    op.create_index(
        "admin_sessions_principal", "admin_sessions", ["principal_id", "revoked_at", "expires_at"]
    )
    op.create_index("admin_sessions_expiry", "admin_sessions", ["expires_at"])
    op.create_table(
        "login_handoffs",
        f("handoff_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("browser_state_hash", "HASH"),
        f("nonce_hash", "HASH", unique=True),
        f("code_hash", "HASH", nullable=True, unique=True),
        f("target_origin", "ORIGIN"),
        f("issuer", "REF", nullable=True),
        f("subject", "TEXT", nullable=True),
        f("actor_issuer", "REF", nullable=True),
        f("actor_subject", "TEXT", nullable=True),
        f("member_id_hint", "ID", nullable=True),
        f("assignment_revision", "REV"),
        f("access_epoch", "REV"),
        f("state", "CODE"),
        f("expires_at", "TIME"),
        f("redeemed_at", "TIME", nullable=True),
        f("created_at", "TIME"),
        fk("operator_id", "operators.operator_id"),
        f("attempt_id", "ID"),
        f("managed_session_id", "ID"),
        f("identity_operation_id", "ID"),
        f("source_receipt_ref", "REF", nullable=True),
        fk("attempt_id", "login_attempts.attempt_id"),
        fk("managed_session_id", "managed_identity_sessions.managed_session_id"),
        fk("identity_operation_id", "identity_commands.operation_id"),
        sa.CheckConstraint(
            "(issuer IS NULL AND subject IS NULL AND code_hash IS NULL) OR "
            "(issuer IS NOT NULL AND subject IS NOT NULL AND code_hash IS NOT NULL)",
            name="ck_identity_together",
        ),
        sa.CheckConstraint(
            "(actor_issuer IS NULL AND actor_subject IS NULL) OR "
            "(actor_issuer IS NOT NULL AND actor_subject IS NOT NULL)",
            name="ck_handoff_actor_together",
        ),
        sa.CheckConstraint("state!='initiated' OR code_hash IS NULL", name="ck_unissued"),
        sa.CheckConstraint(
            "(redeemed_at IS NULL)=(source_receipt_ref IS NULL)", name="ck_receipt_together"
        ),
        c("state", "initiated issued redeeming redeemed expired"),
        sa.CheckConstraint(
            "expires_at>created_at AND expires_at-created_at<=300000", name="ck_handoff_lifetime"
        ),
        sa.CheckConstraint(
            (
                "state NOT IN ('issued','redeeming','redeemed') OR (code_hash IS NOT NULL AND "
                "issuer IS NOT NULL AND subject IS NOT NULL)"
            ),
            name="ck_issued_identity",
        ),
        sa.CheckConstraint(
            (
                "(state='redeemed' AND redeemed_at IS NOT NULL AND "
                "redeemed_at>=created_at AND redeemed_at<expires_at) OR "
                "(state!='redeemed' AND redeemed_at IS NULL)"
            ),
            name="ck_redemption",
        ),
    )
    op.create_index("login_handoffs_expiry", "login_handoffs", ["expires_at"])
    op.create_index("login_handoffs_operator", "login_handoffs", ["operator_id", "state"])


def _operations():
    op.create_table(
        "operations",
        f("operation_id", "ID", primary=True),
        f("operator_id", "ID", nullable=True),
        f("component_deployment_id", "ID", nullable=True),
        f("kind", "CODE"),
        f("idempotency_key", "KEY"),
        f("request_hash", "HASH"),
        f("request_json", "JSON"),
        f("actor_principal_id", "ID", nullable=True),
        f("system_actor", "REF", nullable=True),
        f("expected_revision", "REV", nullable=True),
        f("access_epoch", "REV", nullable=True),
        f("state", "CODE"),
        f("effect_reference", "REF", nullable=True),
        f("result_json", "JSON", nullable=True),
        f("error_code", "CODE", nullable=True),
        f("created_at", "TIME"),
        f("updated_at", "TIME"),
        f("revision", "REV"),
        fk("operator_id", "operators.operator_id"),
        fk("component_deployment_id", "component_deployments.component_deployment_id"),
        fk("actor_principal_id", "admin_principals.principal_id"),
        c(
            "kind",
            "provision repair_runtime disable enable rebind retire maintenance_release "
            "reissue_invitation refresh_source apply_policy check_integrity remediate_integrity "
            "stage_break_glass_primary_transfer break_glass_primary_transfer "
            "cancel_break_glass_primary_transfer",
        ),
        c("state", "pending running needs_attention unknown succeeded failed"),
        sa.UniqueConstraint("kind", "idempotency_key"),
        sa.CheckConstraint(
            "(actor_principal_id IS NULL)!=(system_actor IS NULL)", name="ck_one_actor"
        ),
        sa.CheckConstraint(
            "kind='maintenance_release' OR operator_id IS NOT NULL", name="ck_operator_effect"
        ),
        sa.CheckConstraint(
            "kind!='maintenance_release' OR component_deployment_id IS NOT NULL",
            name="ck_release_assignment",
        ),
        sa.CheckConstraint("updated_at>=created_at", name="ck_operation_time"),
        sa.CheckConstraint(
            (
                "(state='succeeded' AND result_json IS NOT NULL AND error_code IS "
                "NULL) OR (state!='succeeded' AND result_json IS NULL)"
            ),
            name="ck_result",
        ),
        sa.CheckConstraint(
            "state NOT IN ('failed','needs_attention') OR error_code IS NOT NULL",
            name="ck_failure_code",
        ),
    )
    op.create_index(
        "operations_operator", "operations", ["operator_id", "created_at", "operation_id"]
    )
    op.create_index("operations_state", "operations", ["state", "updated_at", "operation_id"])
    op.create_table(
        "operation_events",
        f("operation_id", "ID", primary=True),
        f("sequence", "POSITIVE", primary=True),
        f("event_code", "CODE"),
        f("safe_summary", "TEXT"),
        f("recorded_at", "TIME"),
        fk("operation_id", "operations.operation_id"),
    )
    op.create_table(
        "admin_audit",
        f("audit_id", "ID", primary=True),
        f("actor_ref", "REF"),
        f("action", "CODE"),
        f("operator_id", "ID", nullable=True),
        f("operation_id", "ID", nullable=True),
        f("recorded_at", "TIME"),
        f("safe_facts_json", "AUDIT_JSON"),
        fk("operator_id", "operators.operator_id"),
        fk("operation_id", "operations.operation_id"),
    )
    op.create_index(
        "admin_audit_operator", "admin_audit", ["operator_id", "recorded_at", "audit_id"]
    )
    op.create_index("admin_audit_operation", "admin_audit", ["operation_id"])
    op.create_table(
        "operator_source_observations",
        f("operator_id", "ID", primary=True),
        f("workspace_id", "ID"),
        f("access_epoch", "REV"),
        f("unit_binding_id", "ID", nullable=True),
        f("resource_generation", "REV", nullable=True),
        f("applied_policy_revision", "REV", nullable=True),
        f("active_units", "COUNT", nullable=True),
        f("unit_measured_at", "TIME", nullable=True),
        f("unit_reported_at", "TIME", nullable=True),
        f("unit_source_revision", "REV", nullable=True),
        f("unit_state", "CODE", nullable=True),
        f("unit_overage_since", "TIME", nullable=True),
        sa.CheckConstraint(
            "(unit_state IS NULL AND unit_binding_id IS NULL AND resource_generation IS NULL AND "
            "applied_policy_revision IS NULL AND active_units IS NULL AND unit_measured_at IS NULL "
            "AND unit_reported_at IS NULL AND unit_source_revision IS NULL) OR "
            "(unit_state IS NOT NULL AND unit_binding_id IS NOT "
            "NULL AND resource_generation IS NOT NULL "
            "AND applied_policy_revision IS NOT NULL AND unit_reported_at "
            "IS NOT NULL AND unit_source_revision IS NOT NULL AND "
            "((unit_state='unavailable' AND active_units IS NULL AND unit_measured_at IS NULL) OR "
            "(unit_state IN ('known','stale') AND active_units "
            "IS NOT NULL AND unit_measured_at IS NOT NULL "
            "AND unit_measured_at<=unit_reported_at)))",
            name="ck_unit_observation",
        ),
        f("effective_enabled", "BOOLEAN", nullable=True),
        f("usage_bytes", "COUNT", nullable=True),
        f("usable_bytes", "POSITIVE", nullable=True),
        f("sqlite_bytes", "COUNT", nullable=True),
        f("r2_dedup_bytes", "COUNT", nullable=True),
        f("r2_object_count", "COUNT", nullable=True),
        sa.Column("degraded_modules_json", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "degraded_modules_json IS NULL OR ("
            "json_valid(degraded_modules_json) AND json_type(degraded_modules_json) = 'array' "
            "AND length(degraded_modules_json) <= 2048)",
            name="ck_source_obs_degraded_modules",
        ),
        f("source_revision", "REV", nullable=True),
        f("observed_at", "TIME", nullable=True),
        f("checked_at", "TIME"),
        f("freshness_state", "CODE"),
        f("revision", "REV"),
        fk("operator_id workspace_id", "operators.operator_id operators.workspace_id"),
        c("freshness_state", "known stale unknown unavailable"),
        sa.CheckConstraint(
            (
                "(freshness_state IN ('known','stale') AND effective_enabled IS NOT NULL AND "
                "usage_bytes IS NOT NULL AND "
                "source_revision IS NOT NULL AND observed_at IS NOT NULL AND "
                "checked_at>=observed_at) OR "
                "(freshness_state IN ('unknown','unavailable') AND effective_enabled IS NULL AND "
                "usage_bytes IS NULL AND usable_bytes IS NULL AND "
                "sqlite_bytes IS NULL AND r2_dedup_bytes IS NULL AND r2_object_count IS NULL AND "
                "source_revision IS NULL AND observed_at IS NULL)"
            ),
            name="ck_source_obs_freshness",
        ),
    )
    op.create_index(
        "operator_source_observations_state",
        "operator_source_observations",
        ["freshness_state", "checked_at", "operator_id"],
    )
    op.create_index(
        "operator_source_observations_pair",
        "operator_source_observations",
        ["operator_id", "workspace_id"],
    )
    op.create_table(
        "workspace_recovery_status",
        f("operator_id", "ID", primary=True),
        f("workspace_id", "ID"),
        f("source_epoch", "REV"),
        f("source_revision", "REV"),
        f("latest_point_ref", "REF", nullable=True),
        f("captured_at", "TIME", nullable=True),
        f("verified_at", "TIME", nullable=True),
        f("checked_at", "TIME"),
        f("observed_at", "TIME"),
        f("dirty_since", "TIME", nullable=True),
        f("protection_state", "CODE"),
        f("active_operation_ref", "REF", nullable=True),
        f("revision", "REV"),
        fk("operator_id workspace_id", "operators.operator_id operators.workspace_id"),
        c("protection_state", "healthy unchanged overdue unavailable unknown"),
        sa.CheckConstraint(
            (
                "verified_at IS NULL OR (latest_point_ref IS NOT NULL AND captured_at "
                "IS NOT NULL AND verified_at>=captured_at)"
            ),
            name="ck_verified_point",
        ),
        sa.CheckConstraint("observed_at>=checked_at", name="ck_observed_time"),
    )
    op.create_index(
        "workspace_recovery_status_state",
        "workspace_recovery_status",
        ["protection_state", "observed_at", "operator_id"],
    )
    op.create_table(
        "workspace_subscriptions",
        f("operator_id", "ID", primary=True),
        f("workspace_id", "ID", unique=True),
        f("desired_policy_id", "ID"),
        f("desired_lifecycle", "CODE"),
        f("desired_effective_at", "TIME"),
        f("desired_expires_at", "TIME", nullable=True),
        f("desired_assignment_revision", "REV"),
        f("authorization_basis", "CODE"),
        f("terms_ref", "REF", nullable=True),
        f("dispatch_status", "CODE"),
        f("last_operation_id", "ID", nullable=True),
        f("last_idempotency_key", "KEY", nullable=True),
        f("last_binding_id", "ID", nullable=True),
        f("last_resource_generation", "REV", nullable=True),
        f("last_access_epoch", "REV", nullable=True),
        f("last_expected_revision", "REV", nullable=True),
        f("effective_policy_id", "ID", nullable=True),
        f("effective_plan_code", "CODE", nullable=True),
        f("effective_policy_version", "POSITIVE", nullable=True),
        f("effective_max_units", "POSITIVE", nullable=True),
        f("effective_max_members", "POSITIVE", nullable=True),
        f("effective_storage_mode", "CODE", nullable=True),
        f("effective_lifecycle", "CODE", nullable=True),
        f("effective_starts_at", "TIME", nullable=True),
        f("effective_expires_at", "TIME", nullable=True),
        f("effective_policy_revision", "REV", nullable=True),
        f("effective_receipt_ref", "REF", nullable=True),
        f("effective_confirmed_at", "TIME", nullable=True),
        f("created_at", "TIME"),
        f("updated_at", "TIME"),
        f("revision", "REV"),
        fk("operator_id workspace_id", "operators.operator_id operators.workspace_id"),
        fk("desired_policy_id", "workspace_policies.policy_id"),
        fk("effective_policy_id", "workspace_policies.policy_id"),
        fk("last_operation_id", "operations.operation_id"),
        c("desired_lifecycle", "active trial grace expired cancelled"),
        c(
            "authorization_basis",
            "pilot_grant trial_claim manual_paid complimentary promotion correction",
        ),
        c("dispatch_status", "pending confirmed rejected checking"),
        sa.CheckConstraint(
            "effective_plan_code IS NULL OR effective_plan_code IN "
            "('pilot','trial','starter','growth','professional','business','custom')",
            name="ck_sub_effective_plan_code",
        ),
        sa.CheckConstraint(
            "effective_storage_mode IS NULL OR effective_storage_mode='unmetered_fair_use'",
            name="ck_sub_effective_storage_mode",
        ),
        sa.CheckConstraint(
            "effective_lifecycle IS NULL OR effective_lifecycle IN "
            "('active','trial','grace','expired','cancelled')",
            name="ck_sub_effective_lifecycle",
        ),
        sa.CheckConstraint(
            "desired_expires_at IS NULL OR desired_expires_at>desired_effective_at",
            name="ck_sub_desired_dates",
        ),
        sa.CheckConstraint(
            "effective_expires_at IS NULL OR "
            "(effective_starts_at IS NOT NULL AND effective_expires_at>effective_starts_at)",
            name="ck_sub_effective_dates",
        ),
        sa.CheckConstraint(
            "(effective_policy_id IS NULL AND effective_plan_code IS NULL AND "
            "effective_policy_version IS NULL AND effective_max_units IS NULL AND "
            "effective_max_members IS NULL AND effective_storage_mode IS NULL AND "
            "effective_lifecycle IS NULL AND effective_starts_at IS NULL AND "
            "effective_expires_at IS NULL AND effective_policy_revision IS NULL AND "
            "effective_receipt_ref IS NULL AND effective_confirmed_at IS NULL) OR "
            "(effective_policy_id IS NOT NULL AND effective_plan_code IS NOT NULL AND "
            "effective_policy_version IS NOT NULL AND effective_max_members IS NOT NULL AND "
            "effective_storage_mode IS NOT NULL AND "
            "effective_lifecycle IS NOT NULL AND effective_starts_at IS NOT NULL AND "
            "effective_policy_revision IS NOT NULL AND effective_receipt_ref IS NOT NULL AND "
            "effective_confirmed_at IS NOT NULL AND "
            "((effective_plan_code='pilot' AND effective_max_units IS NULL) OR "
            "(effective_plan_code!='pilot' AND effective_max_units IS NOT NULL)))",
            name="ck_sub_effective_snapshot",
        ),
        sa.CheckConstraint(
            "dispatch_status!='confirmed' OR ("
            "effective_policy_id=desired_policy_id AND "
            "effective_policy_revision=desired_assignment_revision AND "
            "effective_lifecycle=desired_lifecycle AND "
            "effective_starts_at=desired_effective_at AND "
            "effective_expires_at IS desired_expires_at)",
            name="ck_sub_confirmed_matches_desired",
        ),
        sa.CheckConstraint(
            "(last_operation_id IS NULL AND last_idempotency_key IS NULL AND "
            "last_binding_id IS NULL AND last_resource_generation IS NULL AND "
            "last_access_epoch IS NULL AND last_expected_revision IS NULL) OR "
            "(last_operation_id IS NOT NULL AND last_idempotency_key IS NOT NULL AND "
            "last_binding_id IS NOT NULL AND last_resource_generation IS NOT NULL AND "
            "last_access_epoch IS NOT NULL AND last_expected_revision IS NOT NULL)",
            name="ck_sub_operation_binding",
        ),
        sa.CheckConstraint("updated_at>=created_at", name="ck_sub_update_time"),
    )
    op.create_index(
        "workspace_subscriptions_status",
        "workspace_subscriptions",
        ["dispatch_status", "operator_id"],
    )
    op.create_index(
        "workspace_subscriptions_lifecycle",
        "workspace_subscriptions",
        ["desired_lifecycle", "operator_id"],
    )
    op.create_index(
        "workspace_subscriptions_policy",
        "workspace_subscriptions",
        ["desired_policy_id", "operator_id"],
    )


def _team_routing():
    op.create_table(
        "workspace_member_routing",
        f("routing_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("invite_id", "ID", nullable=True),
        f("member_id", "ID", nullable=True),
        f("issuer", "REF"),
        sa.Column("subject", sa.Text(), nullable=True),
        f("email_key", "EMAIL"),
        f("role", "CODE"),
        f("status", "CODE"),
        f("expires_at", "TIME", nullable=True),
        f("reservation_expires_at", "TIME", nullable=True),
        f("claimed_at", "TIME", nullable=True),
        f("updated_at", "TIME"),
        f("source_revision", "REV"),
        fk("operator_id", "operators.operator_id"),
        c("role", "primary administrator editor reader"),
        c("status", "invited active removed"),
        sa.CheckConstraint(
            "subject IS NULL OR (typeof(subject)='text' AND length(subject) BETWEEN 1 AND 1024)",
            name="ck_routing_subject",
        ),
        sa.CheckConstraint(
            "(status='invited' AND invite_id IS NOT NULL AND member_id IS NULL "
            "AND subject IS NULL AND expires_at IS NOT NULL) OR "
            "(status='active' AND member_id IS NOT NULL AND subject IS NOT NULL "
            "AND reservation_expires_at IS NULL) OR "
            "(status='removed' AND reservation_expires_at IS NULL "
            "AND (member_id IS NOT NULL OR invite_id IS NOT NULL))",
            name="ck_routing_status_ids",
        ),
        sa.CheckConstraint(
            "(status='invited' AND claimed_at IS NULL) OR "
            "(status='active' AND claimed_at IS NOT NULL) OR "
            "status='removed'",
            name="ck_routing_claimed_at",
        ),
    )
    op.create_index(
        "workspace_member_routing_operator_invite",
        "workspace_member_routing",
        ["operator_id", "invite_id"],
        unique=True,
        sqlite_where=sa.text("invite_id IS NOT NULL"),
    )
    op.create_index(
        "workspace_member_routing_operator_member",
        "workspace_member_routing",
        ["operator_id", "member_id"],
        unique=True,
        sqlite_where=sa.text("member_id IS NOT NULL"),
    )
    op.create_index(
        "workspace_member_routing_v1_active_subject",
        "workspace_member_routing",
        ["issuer", "subject"],
        unique=True,
        sqlite_where=sa.text("status='active'"),
    )
    op.create_index(
        "workspace_member_routing_v1_live_email",
        "workspace_member_routing",
        ["email_key"],
        unique=True,
        sqlite_where=sa.text("status IN ('active','invited')"),
    )
    op.create_index(
        "workspace_member_routing_operator_status",
        "workspace_member_routing",
        ["operator_id", "status", "routing_id"],
    )
    op.create_index(
        "workspace_member_routing_expiry",
        "workspace_member_routing",
        ["status", "expires_at", "reservation_expires_at"],
    )

    op.create_table(
        "break_glass_primary_transfers",
        f("break_glass_id", "ID", primary=True),
        f("operator_id", "ID"),
        f("operation_id", "ID"),
        f("target_kind", "CODE"),
        f("target_member_id", "ID", nullable=True),
        f("target_email_key", "EMAIL", nullable=True),
        f("reason_ref", "REF"),
        f("emergency_override", "BOOLEAN"),
        f("initiated_by_admin_id", "ID"),
        f("cooldown_ends_at", "TIME"),
        f("state", "CODE"),
        f("created_at", "TIME"),
        f("resolved_at", "TIME", nullable=True),
        f("revision", "REV"),
        fk("operator_id", "operators.operator_id"),
        fk("operation_id", "operations.operation_id"),
        fk("initiated_by_admin_id", "admin_principals.principal_id"),
        c("target_kind", "promote_admin rebind_email"),
        c("state", "cooldown_pending vetoed pending_claim completed cancelled"),
        sa.CheckConstraint(
            "(target_kind='promote_admin' AND target_member_id IS NOT NULL "
            "AND target_email_key IS NULL) OR "
            "(target_kind='rebind_email' AND target_member_id IS NULL "
            "AND target_email_key IS NOT NULL)",
            name="ck_bg_target",
        ),
        sa.CheckConstraint(
            "(state IN ('cooldown_pending','pending_claim') AND resolved_at IS NULL) OR "
            "(state IN ('vetoed','completed','cancelled') AND resolved_at IS NOT NULL "
            "AND resolved_at>=created_at)",
            name="ck_bg_resolved",
        ),
        sa.CheckConstraint("cooldown_ends_at>=created_at", name="ck_bg_cooldown"),
    )
    op.create_index(
        "break_glass_primary_transfers_one_open",
        "break_glass_primary_transfers",
        ["operator_id"],
        unique=True,
        sqlite_where=sa.text("state IN ('cooldown_pending','pending_claim')"),
    )
    op.create_index(
        "break_glass_primary_transfers_operator",
        "break_glass_primary_transfers",
        ["operator_id", "state", "created_at"],
    )


def _guards():
    immutable = helpers["immutable"]
    for table in ("workspace_policies", "capacity_profiles", "operation_events", "admin_audit"):
        immutable(op, table)
    immutable(
        op,
        "qualified_releases",
        (
            "release_id component artifact_kind artifact_digest artifact_ref "
            "compatibility_manifest_ref compatibility_manifest_sha256 "
            "business_schema_revision access_schema_revision admin_schema_revision "
            "admin_recovery_schema_revision inventory_schema_revision "
            "recovery_schema_revision qualification_ref qualified_at"
        ),
    )
    immutable(
        op,
        "operations",
        (
            "operation_id operator_id component_deployment_id kind idempotency_key "
            "request_hash request_json actor_principal_id system_actor "
            "expected_revision access_epoch created_at"
        ),
    )
    op.execute(
        (
            "CREATE TRIGGER operations_terminal BEFORE UPDATE ON operations WHEN "
            "OLD.state IN ('succeeded','failed') BEGIN SELECT RAISE(ABORT, "
            "'terminal operation'); END"
        )
    )
    immutable(
        op,
        "workspace_member_routing",
        "routing_id operator_id issuer email_key",
        retain=True,
    )
    op.execute(
        "CREATE TRIGGER workspace_member_routing_monotonic "
        "BEFORE UPDATE ON workspace_member_routing "
        "WHEN OLD.status='removed' OR NEW.source_revision<OLD.source_revision "
        "BEGIN SELECT RAISE(ABORT, 'stale member routing revision'); END"
    )
    immutable(
        op,
        "break_glass_primary_transfers",
        (
            "break_glass_id operator_id operation_id target_kind target_member_id "
            "target_email_key reason_ref emergency_override initiated_by_admin_id "
            "cooldown_ends_at created_at"
        ),
        retain=True,
    )
    op.execute(
        "CREATE TRIGGER break_glass_primary_transfers_terminal "
        "BEFORE UPDATE ON break_glass_primary_transfers "
        "WHEN OLD.state IN ('vetoed','completed','cancelled') OR NEW.revision!=OLD.revision+1 "
        "BEGIN SELECT RAISE(ABORT, 'terminal break-glass transfer'); END"
    )


def downgrade():
    raise RuntimeError("Greenfield hosted stores do not support downgrade.")


def _checks(*rules):
    return [
        sa.CheckConstraint(rule, name=f"ck_identity_{index}") for index, rule in enumerate(rules)
    ]


def _identity_flows():
    _managed_sessions()
    _login_attempts()
    _continuations()
    _identity_commands()
    op.create_index(
        "managed_identity_sessions_identity",
        "managed_identity_sessions",
        ["issuer", "subject", "purpose", "revoked_at"],
    )
    op.create_index(
        "managed_identity_sessions_expiry",
        "managed_identity_sessions",
        ["provider_valid_until", "managed_session_id"],
    )


def _managed_sessions():
    op.create_table(
        "managed_identity_sessions",
        f("managed_session_id", "ID", primary=True),
        f("cookie_hash", "HASH", unique=True),
        f("purpose", "CODE"),
        f("operator_id", "ID", nullable=True),
        f("issuer", "REF"),
        f("subject", "TEXT"),
        f("email_key", "EMAIL"),
        f("method", "CODE"),
        f("authenticated_at", "TIME"),
        f("mfa_verified_at", "TIME", nullable=True),
        *(
            f(name, "TIME")
            for name in (
                "provider_valid_until",
                "remembered_until",
                "revocation_checked_at",
                "revocation_valid_until",
                "issued_at",
            )
        ),
        f("revoked_at", "TIME", nullable=True),
        f("revision", "REV"),
        fk("operator_id", "operators.operator_id"),
        c("purpose", "operator admin"),
        c("method", "google email_link google_totp"),
        *_checks(
            "(purpose='operator')=(operator_id IS NOT NULL)",
            "authenticated_at<=issued_at AND issued_at<provider_valid_until "
            "AND provider_valid_until<=issued_at+1209600000",
            "issued_at<remembered_until AND remembered_until<=issued_at+2592000000",
            "issued_at<=revocation_checked_at AND revocation_checked_at<provider_valid_until "
            "AND revocation_checked_at<revocation_valid_until "
            "AND revocation_valid_until<=revocation_checked_at+300000 "
            "AND revocation_valid_until<=provider_valid_until",
            "(purpose='admin' AND method='google_totp' AND mfa_verified_at IS NOT NULL "
            "AND authenticated_at<=mfa_verified_at AND mfa_verified_at<=issued_at) OR "
            "(purpose='operator' AND method!='google_totp' AND mfa_verified_at IS NULL)",
            "revoked_at IS NULL OR revoked_at>=issued_at",
        ),
    )
    op.create_index(
        "managed_identity_sessions_operator",
        "managed_identity_sessions",
        ["operator_id", "revoked_at", "provider_valid_until"],
    )


def _login_attempts():
    op.create_table(
        "login_attempts",
        f("attempt_id", "ID", primary=True),
        f("purpose", "CODE"),
        f("operator_id", "ID", nullable=True),
        f("parent_managed_session_id", "ID", nullable=True),
        f("completed_managed_session_id", "ID", nullable=True),
        f("source_attempt_id", "ID", nullable=True),
        f("source_browser_hash", "HASH", nullable=True),
        f("central_browser_hash", "HASH"),
        f("method", "CODE"),
        f("email_key", "EMAIL", nullable=True),
        f("target_origin", "ORIGIN"),
        f("return_path", "TEXT"),
        f("confirmed_request_hash", "HASH", nullable=True),
        f("delivery_attempts", "COUNT", default=0),
        f("last_delivery_at", "TIME", nullable=True),
        f("last_delivery_code", "CODE", nullable=True),
        f("state", "CODE"),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        f("revision", "REV"),
        fk("operator_id", "operators.operator_id"),
        fk("parent_managed_session_id", "managed_identity_sessions.managed_session_id"),
        fk("completed_managed_session_id", "managed_identity_sessions.managed_session_id"),
        c("purpose", "operator_login admin_login renewal recent_auth"),
        c("method", "google email_link google_totp"),
        c("state", "pending verified completed failed superseded expired"),
        *_checks(
            "created_at<expires_at AND expires_at<=created_at+900000",
            "(source_attempt_id IS NULL)=(source_browser_hash IS NULL)",
            "purpose NOT IN ('operator_login','renewal') OR operator_id IS NOT NULL",
            "(operator_id IS NULL AND source_attempt_id IS NULL AND method='google_totp') OR "
            "(operator_id IS NOT NULL AND source_attempt_id IS NOT NULL "
            "AND method!='google_totp' AND purpose!='admin_login')",
            "purpose NOT IN ('renewal','recent_auth') OR parent_managed_session_id IS NOT NULL",
            "completed_managed_session_id IS NULL OR (state='completed' AND method='google')",
            "(purpose='recent_auth')=(confirmed_request_hash IS NOT NULL)",
            "method!='email_link' OR email_key IS NOT NULL",
            "(delivery_attempts=0 AND last_delivery_at IS NULL AND last_delivery_code IS NULL) OR "
            "(delivery_attempts>0 AND method='email_link' AND last_delivery_at IS NOT NULL "
            "AND created_at<=last_delivery_at AND last_delivery_at<expires_at)",
            "last_delivery_code IS NULL OR last_delivery_code IN ('sent','unknown','rejected')",
            "substr(return_path,1,1)='/' AND instr(return_path,'//')=0 "
            "AND instr(return_path,'?')=0 AND instr(return_path,'#')=0",
        ),
    )
    op.create_index("login_attempts_state", "login_attempts", ["state", "expires_at", "attempt_id"])
    op.create_index(
        "login_attempts_operator", "login_attempts", ["operator_id", "created_at", "attempt_id"]
    )


def _continuations():
    op.create_table(
        "email_continuations",
        f("continuation_id", "ID", primary=True),
        f("original_attempt_id", "ID", unique=True),
        f("code_hash", "HASH", unique=True),
        f("central_browser_hash", "HASH"),
        f("operator_id", "ID"),
        f("target_origin", "ORIGIN"),
        f("access_epoch", "REV"),
        f("managed_session_id", "ID", nullable=True),
        f("replacement_attempt_id", "ID", nullable=True, unique=True),
        f("source_attempt_id", "ID", nullable=True),
        f("source_binding_hash", "HASH", nullable=True),
        f("handoff_id", "ID", nullable=True, unique=True),
        f("state", "CODE"),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        f("revision", "REV"),
        fk("original_attempt_id", "login_attempts.attempt_id"),
        fk("replacement_attempt_id", "login_attempts.attempt_id"),
        fk("managed_session_id", "managed_identity_sessions.managed_session_id"),
        fk("operator_id", "operators.operator_id"),
        fk("handoff_id", "login_handoffs.handoff_id"),
        c("state", "verifying unknown verified paired completed rejected expired"),
        *_checks(
            "created_at<expires_at AND expires_at<=created_at+300000",
            "(replacement_attempt_id IS NULL)=(source_attempt_id IS NULL) AND "
            "(replacement_attempt_id IS NULL)=(source_binding_hash IS NULL)",
            "state NOT IN ('verified','paired','completed') OR managed_session_id IS NOT NULL",
            "state NOT IN ('paired','completed') OR replacement_attempt_id IS NOT NULL",
            "replacement_attempt_id IS NULL OR (replacement_attempt_id!=original_attempt_id "
            "AND managed_session_id IS NOT NULL)",
            "state NOT IN ('verifying','verified') OR "
            "(replacement_attempt_id IS NULL AND handoff_id IS NULL)",
            "state!='completed' OR handoff_id IS NOT NULL",
            "handoff_id IS NULL OR replacement_attempt_id IS NOT NULL",
        ),
    )
    op.create_index(
        "email_continuations_state",
        "email_continuations",
        ["state", "expires_at", "continuation_id"],
    )
    op.create_index(
        "email_continuations_operator",
        "email_continuations",
        ["operator_id", "created_at", "continuation_id"],
    )


def _identity_commands():
    op.create_table(
        "identity_commands",
        f("operation_id", "ID", primary=True),
        f("kind", "CODE"),
        f("idempotency_key", "KEY"),
        f("request_hash", "HASH"),
        f("operator_id", "ID", nullable=True),
        f("managed_session_id", "ID"),
        f("attempt_id", "ID", nullable=True),
        f("access_epoch", "REV", nullable=True),
        f("state", "CODE"),
        f("result_json", "JSON", nullable=True),
        f("source_receipt_ref", "REF", nullable=True),
        f("created_at", "TIME"),
        f("updated_at", "TIME"),
        f("revision", "REV"),
        fk("operator_id", "operators.operator_id"),
        fk("managed_session_id", "managed_identity_sessions.managed_session_id"),
        fk("attempt_id", "login_attempts.attempt_id"),
        c(
            "kind",
            "claim pair_email_continuation issue_handoff redeem_handoff renew_session "
            "revoke_session revoke_all recent_auth",
        ),
        c("state", "pending unknown succeeded rejected"),
        sa.UniqueConstraint("kind", "idempotency_key"),
        *_checks(
            "(operator_id IS NULL)=(access_epoch IS NULL)",
            "kind NOT IN ('claim','pair_email_continuation','issue_handoff','redeem_handoff',"
            "'renew_session') OR (attempt_id IS NOT NULL AND operator_id IS NOT NULL)",
            "updated_at>=created_at",
            "(state='succeeded')=(result_json IS NOT NULL)",
        ),
    )
    op.create_index(
        "identity_commands_state", "identity_commands", ["state", "updated_at", "operation_id"]
    )
    op.create_index(
        "identity_commands_operator",
        "identity_commands",
        ["operator_id", "created_at", "operation_id"],
    )


def _guard(table, label, condition):
    op.execute(
        f"CREATE TRIGGER {table}_{label} BEFORE UPDATE ON {table} WHEN {condition} "
        "BEGIN SELECT RAISE(ABORT, 'immutable identity evidence'); END"
    )


def _once(table, columns):
    for column in columns.split():
        _guard(
            table,
            column + "_once",
            f"OLD.{column} IS NOT NULL AND NEW.{column} IS NOT OLD.{column}",
        )


def _identity_guards():
    intents = {
        "login_attempts": "attempt_id purpose operator_id parent_managed_session_id "
        "source_attempt_id source_browser_hash central_browser_hash method target_origin "
        "return_path confirmed_request_hash created_at expires_at",
        "email_continuations": "continuation_id original_attempt_id code_hash "
        "central_browser_hash operator_id target_origin access_epoch created_at",
        "managed_identity_sessions": "managed_session_id cookie_hash purpose operator_id issuer "
        "subject email_key method authenticated_at mfa_verified_at issued_at "
        "provider_valid_until remembered_until",
        "identity_commands": "operation_id kind idempotency_key request_hash operator_id "
        "managed_session_id attempt_id access_epoch created_at",
        "login_handoffs": "handoff_id operator_id browser_state_hash nonce_hash target_origin "
        "assignment_revision access_epoch expires_at created_at attempt_id managed_session_id "
        "identity_operation_id",
        "admin_sessions": "session_hash principal_id csrf_hash generation authenticated_at "
        "mfa_verified_at expires_at managed_session_id managed_valid_until",
    }
    for table, columns in intents.items():
        helpers["immutable"](op, table, columns, retain=False)
    terminals = {
        "login_attempts": "'completed','failed','superseded','expired'",
        "email_continuations": "'completed','rejected','expired'",
        "identity_commands": "'succeeded','rejected'",
        "login_handoffs": "'redeemed','expired'",
    }
    for table, states in terminals.items():
        _guard(table, "terminal", f"OLD.state IN ({states})")
    _once(
        "email_continuations",
        "managed_session_id replacement_attempt_id source_attempt_id "
        "source_binding_hash handoff_id",
    )
    _guard(
        "email_continuations",
        "expires_at_tighten",
        "NEW.expires_at > OLD.expires_at OR "
        "(OLD.managed_session_id IS NOT NULL AND NEW.expires_at IS NOT OLD.expires_at)",
    )
    _once(
        "login_handoffs",
        "issuer subject actor_issuer actor_subject member_id_hint "
        "code_hash redeemed_at source_receipt_ref",
    )
    _once("identity_commands", "source_receipt_ref")
    _once("login_attempts", "completed_managed_session_id")
    for table in ("admin_sessions", "managed_identity_sessions"):
        _once(table, "revoked_at")
    _guard("login_attempts", "progress", "OLD.state='verified' AND NEW.state='pending'")
    _guard(
        "login_attempts",
        "delivery",
        "NEW.delivery_attempts<OLD.delivery_attempts OR "
        "(OLD.last_delivery_at IS NOT NULL AND "
        "(NEW.last_delivery_at IS NULL OR NEW.last_delivery_at<OLD.last_delivery_at))",
    )
    _guard(
        "email_continuations",
        "progress",
        "(OLD.managed_session_id IS NOT NULL AND NEW.state='verifying') OR "
        "(OLD.replacement_attempt_id IS NOT NULL AND NEW.state IN ('verifying','verified'))",
    )
    _guard(
        "login_handoffs",
        "progress",
        "(OLD.state='issued' AND NEW.state='initiated') OR "
        "(OLD.state='redeeming' AND NEW.state IN ('initiated','issued'))",
    )
    _guard(
        "managed_identity_sessions",
        "observation",
        "NEW.revocation_checked_at<OLD.revocation_checked_at OR "
        "NEW.revocation_valid_until<OLD.revocation_valid_until",
    )
    _identity_reverse_indexes()
    _result_guards()


def _identity_reverse_indexes():
    references = {
        "login_attempts": "parent_managed_session_id completed_managed_session_id",
        "identity_commands": "attempt_id managed_session_id",
        "login_handoffs": "attempt_id managed_session_id identity_operation_id",
        "email_continuations": "managed_session_id",
        "admin_sessions": "managed_session_id",
    }
    for table, columns in references.items():
        for column in columns.split():
            op.create_index(f"{table}_{column}", table, [column])


def _result_guards():
    # Closed result vocabulary: schema checks cannot verify a remote source receipt.
    valid = (
        "json_valid(NEW.result_json) AND json_type(NEW.result_json)='object' "
        "AND json_extract(NEW.result_json,'$.version') IS 1 "
        "AND json_type(NEW.result_json,'$.version')='integer' "
        "AND json_extract(NEW.result_json,'$.kind') IS NEW.kind "
        "AND json_type(NEW.result_json,'$.result_id')='text' "
        "AND length(json_extract(NEW.result_json,'$.result_id'))=36 "
        "AND substr(json_extract(NEW.result_json,'$.result_id'),9,1)='-' "
        "AND substr(json_extract(NEW.result_json,'$.result_id'),14,1)='-' "
        "AND substr(json_extract(NEW.result_json,'$.result_id'),19,1)='-' "
        "AND substr(json_extract(NEW.result_json,'$.result_id'),24,1)='-' "
        "AND length(replace(json_extract(NEW.result_json,'$.result_id'),'-',''))=32 "
        "AND replace(json_extract(NEW.result_json,'$.result_id'),'-','') "
        "NOT GLOB '*[^0-9a-f]*' "
        "AND json_type(NEW.result_json,'$.source_receipt_ref') IS NOT NULL "
        "AND json_extract(NEW.result_json,'$.source_receipt_ref') IS NEW.source_receipt_ref "
        "AND (SELECT count(*) FROM json_each(NEW.result_json))=4 "
        "AND NOT EXISTS (SELECT 1 FROM json_each(NEW.result_json) "
        "WHERE key NOT IN ('version','kind','result_id','source_receipt_ref'))"
    )
    for action in ("INSERT", "UPDATE"):
        op.execute(
            f"CREATE TRIGGER identity_commands_result_{action.lower()} BEFORE {action} "
            "ON identity_commands WHEN NEW.result_json IS NOT NULL AND "
            f"COALESCE(({valid}),0)=0 BEGIN SELECT RAISE(ABORT, 'invalid identity result'); END"
        )


def _mail_reservations():
    table = "identity_mail_reservations"
    op.create_table(
        table,
        f("operation_id", "ID", primary=True),
        f("deployment_id", "ID"),
        f("scope", "JSON"),
        f("kind", "CODE"),
        f("idempotency_key", "KEY"),
        f("request_hash", "HASH"),
        f("destination_hash", "HASH", nullable=True),
        f("network_hash", "HASH", nullable=True),
        f("reserved_at", "TIME"),
        f("redact_after", "TIME"),
        sa.UniqueConstraint("deployment_id", "scope", "kind", "idempotency_key"),
        sa.CheckConstraint("redact_after=reserved_at+90000000", name="ck_mail_retention"),
        sa.CheckConstraint(
            "(destination_hash IS NULL)=(network_hash IS NULL)", name="ck_mail_redaction"
        ),
    )
    for suffix, columns in {
        "destination": ["deployment_id", "destination_hash", "reserved_at"],
        "network": ["deployment_id", "network_hash", "reserved_at"],
        "day": ["deployment_id", "reserved_at"],
        "cleanup": ["deployment_id", "redact_after", "operation_id"],
    }.items():
        op.create_index(
            table + "_" + suffix,
            table,
            columns,
            sqlite_where=sa.text("destination_hash IS NOT NULL") if suffix == "cleanup" else None,
        )
    helpers["immutable"](
        op,
        table,
        "operation_id deployment_id scope kind idempotency_key request_hash "
        "reserved_at redact_after",
    )
    _guard(
        table,
        "digest_immutable",
        "(NEW.destination_hash IS NOT OLD.destination_hash OR "
        "NEW.network_hash IS NOT OLD.network_hash) AND NOT "
        "(OLD.destination_hash IS NOT NULL AND NEW.destination_hash IS NULL "
        "AND NEW.network_hash IS NULL)",
    )


def _automation():
    op.create_table(
        "admission_attempts",
        f("operation_id", "ID", primary=True),
        f("idempotency_key", "ID", unique=True),
        f("deployment_id", "ID"),
        f("profile", "CODE"),
        f("principal_id", "ID"),
        f("review_ref", "ID", unique=True),
        f("draft_hash", "HASH"),
        f("decision_hashes", "JSON"),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        f("state", "CODE"),
        fk("deployment_id", "control_meta.deployment_id"),
        fk("principal_id", "admin_principals.principal_id"),
        c("profile", "hosted local_docker"),
        c("state", "open committed closed"),
        sa.CheckConstraint("expires_at=created_at+900000"),
    )
    helpers["immutable"](
        op,
        "admission_attempts",
        "operation_id idempotency_key deployment_id profile principal_id review_ref "
        "draft_hash decision_hashes created_at expires_at",
    )
    op.execute(
        "CREATE TRIGGER attempt_terminal BEFORE UPDATE ON admission_attempts "
        "WHEN OLD.state!='open' OR NEW.state='open' BEGIN "
        "SELECT RAISE(ABORT,'attempt already resolved'); END"
    )
    op.create_index("attempts_actor", "admission_attempts", ["principal_id", "created_at"])
    op.create_table(
        "capacity_refresh_requests",
        f("deployment_id", "ID", primary=True),
        f("requested_at", "TIME"),
        f("snapshot_revision", "COUNT"),
        fk("deployment_id", "control_meta.deployment_id"),
    )

    op.create_table(
        "provisioning_jobs",
        f("operation_id", "ID", primary=True),
        f("deployment_id", "ID"),
        f("profile", "CODE"),
        f("operator_id", "ID"),
        f("workspace_id", "ID"),
        f("host_id", "ID"),
        f("mode", "CODE"),
        f("assignment_revision", "REV"),
        f("access_epoch", "REV"),
        f("release_id", "ID"),
        f("seed_digest", "HASH", nullable=True),
        f("authorization_ref", "REF"),
        f("stage", "CODE"),
        f("state", "CODE"),
        f("attempt", "COUNT"),
        f("next_due_at", "TIME", nullable=True),
        f("lease_owner", "REF", nullable=True),
        f("lease_until", "TIME", nullable=True),
        f("fence", "COUNT"),
        f("last_reason", "CODE", nullable=True),
        f("revision", "REV"),
        fk("deployment_id", "control_meta.deployment_id"),
        fk("operation_id", "operations.operation_id"),
        fk("operator_id workspace_id", "operators.operator_id operators.workspace_id"),
        fk("release_id", "qualified_releases.release_id"),
        c("profile", "hosted local_docker"),
        c("mode", "automatic"),
        c(
            "stage",
            "reserve prepare initialize verify protect ready protect_dispatch send claim activate",
        ),
        c("state", "pending running waiting needs_attention succeeded failed"),
        sa.CheckConstraint(
            "(state='running' AND lease_owner IS NOT NULL AND lease_until IS NOT NULL AND "
            "fence>0) OR (state!='running' AND lease_owner IS NULL AND lease_until IS NULL)"
        ),
        sa.CheckConstraint("state!='pending' OR next_due_at IS NOT NULL"),
    )
    helpers["immutable"](
        op,
        "provisioning_jobs",
        "operation_id deployment_id profile operator_id workspace_id host_id mode "
        "assignment_revision access_epoch release_id seed_digest authorization_ref",
    )
    op.create_index(
        "jobs_directory", "provisioning_jobs", ["deployment_id", "state", "operator_id"]
    )
    op.create_index("jobs_operator", "provisioning_jobs", ["operator_id", "operation_id"])
    for column in ("next_due_at", "lease_until"):
        op.create_index(
            "jobs_" + column,
            "provisioning_jobs",
            ["deployment_id", "profile", "state", column, "operation_id"],
        )
    op.create_index(
        "jobs_active",
        "provisioning_jobs",
        ["operator_id"],
        unique=True,
        sqlite_where=sa.text("state NOT IN ('succeeded','failed')"),
    )
    op.execute(
        "CREATE TRIGGER jobs_owner BEFORE INSERT ON provisioning_jobs WHEN NOT EXISTS "
        "(SELECT 1 FROM operations o JOIN component_deployments d ON "
        "d.component_deployment_id=o.component_deployment_id WHERE "
        "o.operation_id=NEW.operation_id AND o.kind='provision' AND o.state='pending' "
        "AND o.operator_id=NEW.operator_id AND d.operator_id=NEW.operator_id AND "
        "d.deployment_id=NEW.deployment_id AND d.desired_release_id=NEW.release_id AND "
        "o.access_epoch=NEW.access_epoch AND EXISTS (SELECT 1 FROM operators a "
        "WHERE a.operator_id=NEW.operator_id AND a.revision=NEW.assignment_revision "
        "AND a.access_epoch=NEW.access_epoch AND a.setup_state='pending')) "
        "OR EXISTS (SELECT 1 FROM provisioning_jobs "
        "WHERE profile!=NEW.profile OR (operator_id=NEW.operator_id AND state NOT IN "
        "('succeeded','failed'))) BEGIN SELECT RAISE(ABORT,'invalid provisioning "
        "owner'); END"
    )
    op.execute(
        "CREATE TRIGGER jobs_revision BEFORE UPDATE ON provisioning_jobs WHEN "
        "NEW.revision!=OLD.revision+1 OR NEW.fence<OLD.fence OR (NEW.state='running' "
        "AND NEW.lease_owner IS NOT OLD.lease_owner AND NEW.fence<=OLD.fence) BEGIN "
        "SELECT RAISE(ABORT,'invalid job revision'); END"
    )
    op.create_table(
        "provisioning_receipts",
        f("effect_id", "ID", primary=True),
        f("operation_id", "ID"),
        f("stage", "CODE"),
        f("target_revision", "REV"),
        f("fingerprint", "HASH"),
        f("fence", "REV"),
        f("evidence_ref", "REF"),
        f("recorded_at", "TIME"),
        sa.UniqueConstraint("operation_id", "stage", "target_revision"),
        fk("operation_id", "provisioning_jobs.operation_id"),
    )
    helpers["immutable"](op, "provisioning_receipts")
    op.execute(
        "CREATE TRIGGER receipt_owner BEFORE INSERT ON provisioning_receipts WHEN NOT "
        "EXISTS (SELECT 1 FROM provisioning_jobs WHERE operation_id=NEW.operation_id "
        "AND stage=NEW.stage AND state='running' AND fence=NEW.fence AND "
        "lease_until>NEW.recorded_at) BEGIN SELECT RAISE(ABORT,'stale receipt'); END"
    )
    op.create_table(
        "invitation_outbox",
        f("invitation_id", "ID", primary=True),
        f("operation_id", "ID"),
        f("generation", "REV"),
        f("state", "CODE"),
        f("revision", "REV"),
        f("registry_watermark", "REV"),
        f("provider_key", "HASH", unique=True),
        f("sealed_payload", "TEXT", nullable=True),
        f("reserved_at", "TIME", nullable=True),
        f("checkpoint_ref", "REF", nullable=True),
        f("provider_id", "REF", nullable=True, unique=True),
        f("retry_at", "TIME", nullable=True),
        f("reissue_key", "HASH", nullable=True, unique=True),
        f("claim_id", "ID", nullable=True, unique=True),
        f("claim_hash", "HASH", nullable=True),
        f("claim_subject", "TEXT", nullable=True),
        f("claim_phase", "CODE", nullable=True),
        f("binding_receipt", "REF", nullable=True),
        f("activation_receipt", "REF", nullable=True),
        sa.CheckConstraint(
            "claim_phase IN ('reserved','dispatching','unknown','bound','committed',"
            "'active','attention','refused','expired','revoked')"
        ),
        sa.CheckConstraint(
            "(claim_phase IS NULL)=(claim_id IS NULL) AND "
            "(claim_id IS NULL)=(claim_hash IS NULL) AND (claim_id IS NULL)=(claim_subject IS NULL)"
        ),
        sa.CheckConstraint(
            "claim_phase NOT IN ('bound','committed','active') OR binding_receipt IS NOT NULL"
        ),
        sa.CheckConstraint("(activation_receipt IS NOT NULL)=coalesce(claim_phase='active',0)"),
        sa.CheckConstraint(
            "state NOT IN ('sending','uncertain','accepted','delivered','bounced') OR "
            "(reserved_at IS NOT NULL AND checkpoint_ref IS NOT NULL)"
        ),
        sa.CheckConstraint(
            "state NOT IN ('accepted','delivered','bounced','suppressed') OR sealed_payload IS NULL"
        ),
        sa.CheckConstraint("state!='pending' OR sealed_payload IS NOT NULL"),
        fk("invitation_id", "invitations.invitation_id"),
        fk("operation_id", "provisioning_jobs.operation_id"),
        sa.UniqueConstraint("operation_id", "generation"),
        c("state", "pending sending accepted uncertain suppressed failed bounced delivered"),
    )
    for field in (
        "claim_id",
        "claim_hash",
        "claim_subject",
        "binding_receipt",
        "activation_receipt",
    ):
        _once("invitation_outbox", field)
    for field in ("claim_subject", "operation_id"):
        op.create_index(
            "live_claim_" + field,
            "invitation_outbox",
            [field],
            unique=True,
            sqlite_where=sa.text("claim_phase NOT IN ('expired','revoked','refused')"),
        )
    op.create_index("outbox_due", "invitation_outbox", ["state", "retry_at", "invitation_id"])
    op.create_index("outbox_budget", "invitation_outbox", ["reserved_at"])
    op.execute("""CREATE TRIGGER outbox_suppress AFTER UPDATE OF state ON invitations
        WHEN NEW.state IN ('expired','revoked','claimed') BEGIN
        UPDATE invitation_outbox SET state='suppressed',sealed_payload=NULL,revision=revision+1
        WHERE invitation_id=NEW.invitation_id AND state!='suppressed'; END""")
    helpers["immutable"](
        op,
        "invitation_outbox",
        "invitation_id operation_id generation registry_watermark provider_key reissue_key",
    )
    op.execute(
        "CREATE TRIGGER outbox_owner BEFORE INSERT ON invitation_outbox WHEN NOT EXISTS "
        "(SELECT 1 FROM provisioning_jobs j JOIN invitations i ON "
        "i.operator_id=j.operator_id AND i.access_epoch=j.access_epoch WHERE "
        "j.operation_id=NEW.operation_id AND i.invitation_id=NEW.invitation_id AND "
        "j.state='succeeded') BEGIN SELECT RAISE(ABORT,'invalid invitation owner'); END"
    )
