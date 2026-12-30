"""Retained H03 record validation in a caller-owned snapshot, without remote calls."""

import json

from app.modules.hosted_access.application.identity_evidence import (
    IdentityCommandState,
    SessionReceipt,
)
from app.modules.hosted_access.application.identity_states import (
    AccessSessionState,
    AdminSessionState,
    EmailContinuationState,
    LoginAttemptState,
    LoginHandoffState,
    ManagedIdentitySessionState,
    SourceLoginAttemptState,
)
from app.modules.hosted_access.application.source_contracts import (
    AppliedPolicySnapshot,
    SourceResult,
)
from app.platform.schema_resources import HostedStore

ADMIN_MODELS = {
    "login_attempts": LoginAttemptState,
    "email_continuations": EmailContinuationState,
    "managed_identity_sessions": ManagedIdentitySessionState,
    "login_handoffs": LoginHandoffState,
    "admin_sessions": AdminSessionState,
}
SOURCE_MODELS = {
    "access_sessions": AccessSessionState,
    "source_login_attempts": SourceLoginAttemptState,
}
SESSION_KINDS = {"issue_session", "refresh_session", "revoke_session"}
TEAM_RECEIPT_KINDS = frozenset(
    {
        "create_member_invite",
        "revoke_member_invite",
        "claim_member_invite",
        "change_member_role",
        "remove_member",
        "revoke_member_sessions",
        "initiate_primary_transfer",
        "cancel_primary_transfer",
        "decline_primary_transfer",
        "complete_primary_transfer",
        "stage_break_glass_notice",
        "veto_break_glass_transfer",
        "break_glass_primary_transfer",
    }
)


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate identity result field.")
        result[key] = value
    return result


def _json(value):
    return json.loads(value, object_pairs_hook=_unique_fields)


def validate_identity_records(connection, store):
    """Constant query count, streamed rows; no writer, provider call or readiness grant.

    Executable DDL enforces local constraints. These checks cover typed JSON, encoded
    return paths and relationships which cannot be expressed by a SQLite row CHECK.
    Historical stale/revoked rows remain valid data; this is not request admission.
    """
    if store == HostedStore.RECOVERY:
        _recovery_records(connection)
        return
    if store == HostedStore.ADMIN_RECOVERY:
        _admin_recovery_records(connection)
        return
    if store == HostedStore.EXPORTS:
        from app.modules.exports.infrastructure.schema_validation import validate_exports_records

        validate_exports_records(connection)
        return
    if store not in {HostedStore.ADMIN, HostedStore.HOSTED_ACCESS}:
        return
    models = ADMIN_MODELS if store == HostedStore.ADMIN else SOURCE_MODELS
    for table, model in models.items():
        for row in connection.exec_driver_sql(f"SELECT * FROM main.{table}").mappings():
            fields = dict(row)
            if table in {"source_login_attempts", "access_sessions"}:
                fields["remembered"] = bool(fields["remembered"])
            model.model_validate(fields)
    if store == HostedStore.ADMIN:
        _identity_commands(connection)
        _admin_relationships(connection)
    else:
        snapshot = read_policy_snapshot(connection)
        _source_receipts(connection, snapshot)
        _source_relationships(connection)


def _identity_commands(connection):
    for row in connection.exec_driver_sql("SELECT * FROM main.identity_commands").mappings():
        fields = dict(row)
        raw = fields.pop("result_json")
        fields["result"] = _json(raw) if raw is not None else None
        IdentityCommandState.model_validate(fields)


def _validate_session_receipt(row, fields):
    receipt = SessionReceipt.model_validate(fields)
    if (
        receipt.kind != row["kind"]
        or receipt.operation_id != row["operation_id"]
        or receipt.request_hash != row["request_hash"]
        or receipt.binding.access_epoch != row["access_epoch"]
        or receipt.source_revision != row["source_revision"]
    ):
        raise ValueError("Session receipt does not retain its original intent/fences.")


def _validate_control_receipt(row, fields, initialized):
    result = SourceResult.model_validate(fields)
    applied = None
    if row["kind"] in {"initialize_binding", "apply_policy"}:
        applied = result.applied_policy
        if applied is None or result.receipt_ref != "source-receipt:" + row["operation_id"]:
            raise ValueError("Missing policy receipt evidence.")
        if row["kind"] == "initialize_binding":
            _require_initial_receipt(row, result, initialized)
            initialized = True
    if result.access_epoch != row["access_epoch"]:
        raise ValueError("Control receipt does not retain its original access fence.")
    return applied, initialized


def _source_receipts(connection, snapshot):
    latest = None
    latest_revision = 0
    initialized = False
    for row in connection.exec_driver_sql("SELECT * FROM main.access_receipts").mappings():
        fields = _json(row["result_json"])
        if row["kind"] in SESSION_KINDS:
            _validate_session_receipt(row, fields)
        elif row["kind"] in TEAM_RECEIPT_KINDS:
            if not isinstance(fields, dict) or not fields:
                raise ValueError("Team receipt must retain a non-empty JSON object.")
        else:
            applied, initialized = _validate_control_receipt(row, fields, initialized)
            if applied is not None and row["source_revision"] > latest_revision:
                latest_revision = row["source_revision"]
                latest = applied

    if latest != snapshot or (snapshot is not None and not initialized):
        raise ValueError("Retained policy does not match the latest source receipt.")


def _require_initial_receipt(row, result, initialized):
    if (
        initialized
        or row["source_revision"] != 1
        or result.applied_policy.policy_revision != 1
        or result.effective_enabled
        or result.revocation is not None
    ):
        raise ValueError("Invalid initial policy receipt.")


def read_policy_snapshot(connection) -> AppliedPolicySnapshot | None:
    row = (
        connection.exec_driver_sql(
            "SELECT effective_policy_id, plan_code, policy_version, max_units, max_members, "
            "storage_mode, usable_bytes, subscription_lifecycle, "
            "subscription_effective_at, subscription_expires_at, policy_revision "
            "FROM main.access_meta WHERE id=1"
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return
    return AppliedPolicySnapshot(
        policy_id=row["effective_policy_id"],
        plan_code=row["plan_code"],
        policy_version=row["policy_version"],
        max_units=row["max_units"],
        max_members=row["max_members"],
        storage_mode=row["storage_mode"],
        usable_bytes=row["usable_bytes"],
        subscription_lifecycle=row["subscription_lifecycle"],
        subscription_effective_at=row["subscription_effective_at"],
        subscription_expires_at=row["subscription_expires_at"],
        policy_revision=row["policy_revision"],
    )


def _source_relationships(connection):
    invalid = connection.exec_driver_sql("""
        SELECT 1 FROM main.access_meta m
        WHERE m.id=1 AND m.effective_access='enabled' AND NOT EXISTS (
            SELECT 1 FROM main.workspace_members wm
            WHERE wm.operator_id=m.operator_id AND wm.role='primary' AND wm.status='active'
              AND wm.issuer=m.issuer AND wm.subject=m.subject
        )
        UNION ALL
        SELECT 1 FROM main.workspace_members wm
        LEFT JOIN main.access_meta m ON m.id=1
        WHERE m.id IS NULL OR wm.operator_id!=m.operator_id
        UNION ALL
        SELECT 1 FROM main.workspace_member_invites wi
        LEFT JOIN main.access_meta m ON m.id=1
        WHERE m.id IS NULL OR wi.operator_id!=m.operator_id
        UNION ALL
        SELECT 1 FROM main.primary_transfer_requests tr
        LEFT JOIN main.access_meta m ON m.id=1
        WHERE m.id IS NULL OR tr.operator_id!=m.operator_id
        UNION ALL
        SELECT 1 FROM main.access_break_glass_notices bg
        LEFT JOIN main.access_meta m ON m.id=1
        WHERE m.id IS NULL OR bg.operator_id!=m.operator_id
        UNION ALL
        SELECT 1 FROM main.access_sessions s
        JOIN main.workspace_members wm ON wm.member_id=s.member_id
        WHERE s.member_session_generation>wm.session_generation
           OR s.actor_subject!=wm.subject
           OR (s.revoked_at IS NULL AND wm.status='removed' AND s.expires_at>wm.removed_at)
        UNION ALL
        SELECT 1 FROM main.export_admission_receipts er
        LEFT JOIN main.access_meta m ON m.id=1
        JOIN main.source_recent_challenges rc ON rc.challenge_id=er.challenge_id
        JOIN main.access_sessions s ON s.session_id=er.session_id
        JOIN main.workspace_members wm ON wm.member_id=er.member_id
        WHERE m.id IS NULL
           OR er.operator_id!=m.operator_id
           OR er.workspace_generation>m.restore_generation
           OR er.access_epoch>m.access_epoch
           OR er.session_generation>m.session_generation
           OR er.member_session_generation>wm.session_generation
           OR er.expires_at>s.expires_at
           OR rc.consumed_at IS NULL
           OR rc.session_id!=er.session_id
           OR s.member_id!=er.member_id
        UNION ALL
        SELECT 1 FROM main.export_download_grants eg
        LEFT JOIN main.access_meta m ON m.id=1
        JOIN main.source_recent_challenges rc ON rc.challenge_id=eg.challenge_id
        JOIN main.access_sessions s ON s.session_id=eg.session_id
        JOIN main.workspace_members wm ON wm.member_id=eg.member_id
        LEFT JOIN main.export_admission_receipts er ON er.receipt_id=eg.receipt_id
        WHERE m.id IS NULL
           OR eg.operator_id!=m.operator_id
           OR eg.workspace_generation>m.restore_generation
           OR eg.access_epoch>m.access_epoch
           OR eg.session_generation>m.session_generation
           OR eg.member_session_generation>wm.session_generation
           OR eg.expires_at>s.expires_at
           OR rc.consumed_at IS NULL
           OR rc.session_id!=eg.session_id
           OR s.member_id!=eg.member_id
           OR (
               eg.receipt_id IS NOT NULL AND (
                   er.receipt_id IS NULL
                   OR eg.operator_id!=er.operator_id
                   OR eg.workspace_generation!=er.workspace_generation
                   OR eg.member_id!=er.member_id
                   OR eg.session_id!=er.session_id
                   OR eg.challenge_id!=er.challenge_id
                   OR eg.access_epoch!=er.access_epoch
                   OR eg.session_generation!=er.session_generation
                   OR eg.member_session_generation!=er.member_session_generation
               )
           )
        LIMIT 1
    """).first()
    if invalid is not None:
        raise ValueError("Retained hosted access member relationships are invalid.")


def _admin_relationships(connection):
    invalid = connection.exec_driver_sql("""
        SELECT 1 FROM main.admin_sessions s
        JOIN main.managed_identity_sessions m ON m.managed_session_id=s.managed_session_id
        JOIN main.admin_principals p ON p.principal_id=s.principal_id
        WHERE m.purpose!='admin' OR p.issuer!=m.issuer OR p.subject!=m.subject
          OR s.authenticated_at!=m.authenticated_at OR s.mfa_verified_at!=m.mfa_verified_at
          OR s.managed_valid_until>m.provider_valid_until
          OR s.revocation_valid_until>m.revocation_valid_until
        UNION ALL
        SELECT 1 FROM main.identity_commands c
        JOIN main.managed_identity_sessions m ON m.managed_session_id=c.managed_session_id
        LEFT JOIN main.login_attempts a ON a.attempt_id=c.attempt_id
        WHERE c.operator_id IS NOT m.operator_id
           OR (c.attempt_id IS NOT NULL AND a.operator_id IS NOT c.operator_id)
        UNION ALL
        SELECT 1 FROM main.login_attempts a
        JOIN main.managed_identity_sessions m ON m.managed_session_id=a.parent_managed_session_id
        WHERE a.operator_id IS NOT m.operator_id
        UNION ALL
        SELECT 1 FROM main.login_attempts a
        JOIN main.managed_identity_sessions m ON m.managed_session_id=a.completed_managed_session_id
        WHERE a.operator_id IS NOT m.operator_id OR m.method!='google' OR m.purpose!='operator'
        UNION ALL
        SELECT 1 FROM main.login_handoffs h
        JOIN main.managed_identity_sessions m ON m.managed_session_id=h.managed_session_id
        JOIN main.login_attempts a ON a.attempt_id=h.attempt_id
        JOIN main.identity_commands c ON c.operation_id=h.identity_operation_id
        WHERE m.purpose!='operator' OR m.operator_id!=h.operator_id
          OR a.operator_id IS NOT h.operator_id OR c.operator_id IS NOT h.operator_id
          OR c.managed_session_id!=h.managed_session_id OR c.attempt_id IS NOT h.attempt_id
          OR a.source_browser_hash IS NOT h.browser_state_hash OR a.target_origin!=h.target_origin
          OR h.expires_at>a.expires_at OR h.expires_at>m.provider_valid_until
          OR (
              h.issuer IS NOT NULL
              AND (
                  COALESCE(h.actor_issuer, h.issuer)!=m.issuer
                  OR COALESCE(h.actor_subject, h.subject)!=m.subject
              )
          )
        UNION ALL
        SELECT 1 FROM main.email_continuations e
        JOIN main.login_attempts a ON a.attempt_id=e.original_attempt_id
        LEFT JOIN main.managed_identity_sessions m ON m.managed_session_id=e.managed_session_id
        WHERE a.method!='email_link' OR a.operator_id IS NOT e.operator_id
          OR a.target_origin!=e.target_origin OR e.expires_at>a.expires_at
          OR (e.managed_session_id IS NOT NULL AND (m.purpose!='operator'
              OR m.operator_id IS NOT e.operator_id OR m.method!='email_link'
              OR m.email_key IS NOT a.email_key OR e.expires_at>m.provider_valid_until))
        UNION ALL
        SELECT 1 FROM main.workspace_subscriptions ws
        JOIN main.operators o ON o.operator_id=ws.operator_id
        WHERE ws.desired_policy_id!=o.desired_policy_id
        UNION ALL
        SELECT 1 FROM main.workspace_subscriptions ws
        JOIN main.workspace_policies wp ON wp.policy_id=ws.effective_policy_id
        WHERE ws.effective_policy_id IS NOT NULL AND (
            ws.effective_plan_code!=wp.plan_code
            OR ws.effective_policy_version!=wp.policy_version
            OR ws.effective_max_units IS NOT wp.max_units
            OR ws.effective_max_members IS NOT wp.max_members
            OR ws.effective_storage_mode!=wp.storage_mode
        )
        UNION ALL
        SELECT 1 FROM main.break_glass_primary_transfers bg
        JOIN main.operations op ON op.operation_id=bg.operation_id
        WHERE op.operator_id IS NOT bg.operator_id
           OR op.kind NOT IN (
               'stage_break_glass_primary_transfer',
               'break_glass_primary_transfer',
               'cancel_break_glass_primary_transfer'
           )
        UNION ALL
        SELECT 1 FROM main.workspace_subscriptions ws
        JOIN main.operations op ON op.operation_id=ws.last_operation_id
        WHERE ws.last_operation_id IS NOT NULL AND (
            op.operator_id IS NOT ws.operator_id
            OR op.kind NOT IN ('provision','apply_policy')
            OR op.idempotency_key!=ws.last_idempotency_key
        )
        UNION ALL
        SELECT 1 FROM main.operators o
        LEFT JOIN main.workspace_subscriptions ws ON ws.operator_id=o.operator_id
        WHERE (ws.effective_policy_revision IS NULL AND o.setup_state IN ('ready_for_claim','active'))
            OR (ws.operator_id IS NULL AND EXISTS (
                SELECT 1 FROM main.component_deployments cd
                WHERE cd.operator_id=o.operator_id AND cd.state='applied'
            )
        )
        LIMIT 1
    """).first()
    if invalid is not None:
        raise ValueError(
            "Retained identity or subscription relationships do not match their owning records."
        )


def _validate_json_objects(connection, table, columns):
    cols = ", ".join(columns)
    for row in connection.exec_driver_sql(f"SELECT {cols} FROM main.{table}").mappings():
        for col in columns:
            raw = row[col]
            if raw is not None:
                parsed = _json(raw)
                if not isinstance(parsed, dict):
                    raise ValueError(f"{table}.{col} must be a JSON object.")


def _recovery_records(connection):
    _validate_json_objects(connection, "recovery_operations", ("request_json", "result_json"))
    _validate_json_objects(connection, "recovery_audit", ("safe_facts_json",))
    invalid = connection.exec_driver_sql("""
        SELECT 1 FROM main.recovery_points p
        LEFT JOIN main.recovery_meta m ON m.id=1
        WHERE m.id IS NULL OR p.workspace_id!=m.workspace_id
        UNION ALL
        SELECT 1 FROM main.recovery_operations o
        LEFT JOIN main.recovery_meta m ON m.id=1
        WHERE m.id IS NULL
        UNION ALL
        SELECT 1 FROM main.recovery_points p
        JOIN main.recovery_operations o ON o.operation_id=p.operation_id
        WHERE o.kind!='backup'
        UNION ALL
        SELECT 1 FROM main.restore_operations r
        JOIN main.recovery_operations o ON o.operation_id=r.operation_id
        WHERE o.kind!='restore' OR o.actor_kind!='operator'
        UNION ALL
        SELECT 1 FROM main.backup_state b
        JOIN main.recovery_points p ON p.point_id=b.last_point_id
        WHERE b.protected_business_revision!=p.business_revision
           OR b.protected_files_generation!=p.files_generation
           OR b.protected_source_generation!=p.source_generation
        LIMIT 1
    """).first()
    if invalid is not None:
        raise ValueError("Retained recovery relationships do not match their owning records.")


def _admin_recovery_records(connection):
    _validate_json_objects(
        connection, "control_recovery_operations", ("request_json", "result_json")
    )
    _validate_json_objects(connection, "control_recovery_audit", ("safe_facts_json",))
    invalid = connection.exec_driver_sql("""
        SELECT 1 FROM main.control_recovery_operations o
        LEFT JOIN main.admin_recovery_meta m ON m.id=1
        WHERE m.id IS NULL
        UNION ALL
        SELECT 1 FROM main.control_recovery_points p
        JOIN main.control_recovery_operations o ON o.operation_id=p.operation_id
        WHERE o.kind!='backup'
        UNION ALL
        SELECT 1 FROM main.control_restore_operations r
        JOIN main.control_recovery_operations o ON o.operation_id=r.operation_id
        WHERE o.kind!='restore' OR o.actor_kind!='admin'
        LIMIT 1
    """).first()
    if invalid is not None:
        raise ValueError(
            "Retained control recovery relationships do not match their owning records."
        )
