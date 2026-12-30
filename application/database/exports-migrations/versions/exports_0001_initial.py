"""Complete greenfield DATA-004 operator exports operational store baseline.

Separate from business SQLite, recovery backups, and R2 evidence. Stores idempotent
export operations, dataset outcomes, append-only operational audit events, and
short-lived transient artifact pointers without retaining cell contents, filenames,
raw proofs, grants, or financial totals in retained metadata.
"""

from pathlib import Path
import runpy

from alembic import op
import sqlalchemy as sa

revision = "exports_0001_initial"
down_revision = None
branch_labels = None
depends_on = None
TABLES = (
    "export_meta",
    "export_operations",
    "export_datasets",
    "export_events",
    "export_transient_results",
)
helpers = runpy.run_path(str(Path(__file__).resolve().parents[2] / "hosted_ddl.py"))
f = helpers["field"]
c = helpers["choices"]
fk = helpers["foreign"]


def upgrade():
    _meta()
    _operations()
    _datasets()
    _events()
    _transient_results()
    _triggers()


def _meta():
    op.create_table(
        "export_meta",
        f("id", "POSITIVE", primary=True),
        f("workspace_id", "ID", unique=True),
        f("workspace_generation", "REV", default=1),
        f("admissions_suspended", "BOOLEAN", default=0),
        f("suspension_reason_code", "CODE", nullable=True),
        f("updated_at", "TIME"),
        f("revision", "REV", default=1),
        sa.CheckConstraint("id=1", name="ck_export_meta_singleton"),
        sa.CheckConstraint(
            "(admissions_suspended=0 AND suspension_reason_code IS NULL) "
            "OR (admissions_suspended=1 AND suspension_reason_code IS NOT NULL)",
            name="ck_export_meta_suspension",
        ),
    )


def _operations():
    op.create_table(
        "export_operations",
        f("operation_id", "ID", primary=True),
        f("workspace_id", "ID"),
        f("workspace_generation", "REV"),
        f("initiating_member_id", "ID"),
        f("authority_revision", "REV"),
        f("request_key_fingerprint", "HASH"),
        f("selection_digest", "HASH"),
        f("contract_digest", "HASH"),
        f("accepted_version", "REF"),
        f("coverage_scope", "CODE"),
        f("lifecycle_state", "CODE"),
        f("stage", "CODE"),
        f("artifact_state", "CODE"),
        f("created_at", "TIME"),
        f("started_at", "TIME", nullable=True),
        f("snapshot_at_utc", "REF", nullable=True),
        f("completed_at", "TIME", nullable=True),
        f("updated_at", "TIME"),
        f("heartbeat_at", "TIME", nullable=True),
        f("expires_at", "TIME", nullable=True),
        f("artifact_cleaned_at", "TIME", nullable=True),
        f("reserved_bytes", "COUNT", default=0),
        f("package_bytes", "COUNT", nullable=True),
        f("total_rows", "COUNT", nullable=True),
        f("included_dataset_count", "COUNT", default=0),
        f("failed_dataset_count", "COUNT", default=0),
        f("skipped_dataset_count", "COUNT", default=0),
        f("warning_count", "COUNT", default=0),
        f("reason_code", "CODE", nullable=True),
        f("artifact_handle", "KEY", nullable=True),
        f("reusable_selection_json", "JSON", nullable=True),
        f("disclosures_json", "JSON", nullable=True),
        f("metadata_compacted_at", "TIME", nullable=True),
        f("legal_hold", "BOOLEAN", default=0),
        f("retain_until", "TIME"),
        f("revision", "REV", default=1),
        sa.UniqueConstraint(
            "workspace_id",
            "workspace_generation",
            "initiating_member_id",
            "request_key_fingerprint",
            name="uq_export_operations_scoped_key",
        ),
        c("coverage_scope", "core_records full_records"),
        c(
            "lifecycle_state",
            "queued generating validating canceling complete partial canceled failed interrupted",
        ),
        c("stage", "queued preparing_records checking_files canceling ready terminal"),
        c("artifact_state", "none available expired deleted invalidated unavailable"),
        sa.CheckConstraint(
            "updated_at>=created_at AND retain_until>created_at",
            name="ck_export_op_times",
        ),
        sa.CheckConstraint(
            "started_at IS NULL OR started_at>=created_at",
            name="ck_export_op_started",
        ),
        sa.CheckConstraint(
            "completed_at IS NULL OR completed_at>=created_at",
            name="ck_export_op_completed",
        ),
        sa.CheckConstraint(
            "expires_at IS NULL OR (completed_at IS NOT NULL AND expires_at>completed_at)",
            name="ck_export_op_expiry",
        ),
        sa.CheckConstraint(
            "(lifecycle_state IN ('queued','generating','validating','canceling') "
            "AND artifact_state='none' AND artifact_handle IS NULL AND completed_at IS NULL) "
            "OR (lifecycle_state IN ('canceled','failed','interrupted') "
            "AND artifact_state='none' AND artifact_handle IS NULL AND completed_at IS NOT NULL) "
            "OR (lifecycle_state IN ('complete','partial') "
            "AND artifact_state!='none' AND completed_at IS NOT NULL)",
            name="ck_export_op_state_coherence",
        ),
        sa.CheckConstraint(
            "(artifact_state!='available') "
            "OR (artifact_handle IS NOT NULL AND expires_at IS NOT NULL "
            "AND package_bytes IS NOT NULL AND total_rows IS NOT NULL)",
            name="ck_export_op_available_artifact",
        ),
        sa.CheckConstraint(
            "(metadata_compacted_at IS NULL) "
            "OR (reusable_selection_json IS NULL AND disclosures_json IS NULL "
            "AND lifecycle_state IN ('complete','partial','canceled','failed','interrupted'))",
            name="ck_export_op_compaction",
        ),
    )
    op.execute(
        "CREATE UNIQUE INDEX export_operations_one_active_per_workspace "
        "ON export_operations (workspace_id) "
        "WHERE lifecycle_state IN ('queued','generating','validating','canceling')"
    )
    op.create_index(
        "export_operations_member_recent",
        "export_operations",
        ["workspace_id", "initiating_member_id", "created_at", "operation_id"],
    )
    op.create_index(
        "export_operations_artifact_expiry",
        "export_operations",
        ["workspace_id", "artifact_state", "expires_at"],
    )
    op.create_index(
        "export_operations_quota",
        "export_operations",
        ["workspace_id", "lifecycle_state", "completed_at"],
    )
    op.create_index(
        "export_operations_retention",
        "export_operations",
        ["workspace_id", "metadata_compacted_at", "retain_until"],
    )


def _datasets():
    op.create_table(
        "export_datasets",
        f("operation_id", "ID"),
        sa.Column(
            "dataset_key",
            sa.Text(),
            sa.CheckConstraint(
                "typeof(dataset_key)='text' AND length(dataset_key) BETWEEN 3 AND 120 "
                "AND instr(dataset_key,'/')>1 "
                "AND dataset_key NOT GLOB '*[^a-z0-9_/]*'",
                name="ck_dataset_key",
            ),
            nullable=False,
        ),
        f("category", "CODE"),
        f("selection_origin", "CODE"),
        f("disclosure_flags_json", "JSON"),
        f("outcome_status", "CODE"),
        f("row_count", "COUNT", nullable=True),
        f("warning_count", "COUNT", default=0),
        f("reason_code", "CODE", nullable=True),
        f("dependency_reason_code", "CODE", nullable=True),
        f("updated_at", "TIME"),
        sa.PrimaryKeyConstraint("operation_id", "dataset_key", name="pk_export_datasets"),
        fk("operation_id", "export_operations.operation_id"),
        c("selection_origin", "selected required excluded"),
        c("outcome_status", "pending included failed skipped excluded"),
        sa.CheckConstraint(
            "(outcome_status='included' AND row_count IS NOT NULL) "
            "OR (outcome_status IN ('pending','failed','skipped','excluded') "
            "AND row_count IS NULL)",
            name="ck_export_dataset_row_count",
        ),
    )
    op.create_index(
        "export_datasets_operation_status",
        "export_datasets",
        ["operation_id", "outcome_status"],
    )


def _events():
    op.create_table(
        "export_events",
        f("event_id", "ID", primary=True),
        f("workspace_id", "ID"),
        f("workspace_generation", "REV"),
        f("operation_id", "ID", nullable=True),
        f("sequence_no", "POSITIVE"),
        f("correlation_id", "KEY"),
        f("event_type", "CODE"),
        f("actor_kind", "CODE"),
        f("actor_id", "REF"),
        f("session_id", "REF", nullable=True),
        f("occurred_at", "TIME"),
        f("reason_code", "CODE", nullable=True),
        f("measurements_json", "AUDIT_JSON", nullable=True),
        f("retain_until", "TIME"),
        sa.UniqueConstraint("workspace_id", "sequence_no", name="uq_export_events_seq"),
        c(
            "event_type",
            "verification_succeeded verification_failed access_denied "
            "operation_admitted operation_started operation_completed operation_partial "
            "operation_failed operation_interrupted operation_cancel_requested operation_canceled "
            "download_authorized download_denied stream_completed stream_aborted "
            "stream_unknown_delivery artifact_deleted artifact_expired artifact_invalidated "
            "artifact_unavailable cleanup_completed cleanup_failed admin_intervention "
            "generation_fenced retention_compacted",
        ),
        c("actor_kind", "primary member admin system standalone_owner"),
        sa.CheckConstraint("retain_until>occurred_at", name="ck_export_event_retain"),
    )
    op.create_index(
        "export_events_operation_seq",
        "export_events",
        ["operation_id", "sequence_no"],
    )
    op.create_index(
        "export_events_workspace_time",
        "export_events",
        ["workspace_id", "occurred_at", "sequence_no"],
    )


def _transient_results():
    op.create_table(
        "export_transient_results",
        f("operation_id", "ID", primary=True),
        f("artifact_handle", "KEY", unique=True),
        sa.Column("encrypted_summary_blob", sa.LargeBinary(), nullable=True),
        sa.Column("summary_nonce", sa.LargeBinary(), nullable=True),
        f("artifact_sha256", "HASH"),
        f("created_at", "TIME"),
        f("expires_at", "TIME"),
        fk("operation_id", "export_operations.operation_id"),
        sa.CheckConstraint("expires_at>created_at", name="ck_transient_expiry"),
        sa.CheckConstraint(
            "(encrypted_summary_blob IS NULL AND summary_nonce IS NULL) "
            "OR (encrypted_summary_blob IS NOT NULL AND summary_nonce IS NOT NULL "
            "AND length(summary_nonce)=12 AND length(encrypted_summary_blob) BETWEEN 16 AND 65536)",
            name="ck_transient_summary_aead",
        ),
    )


def _triggers():
    helpers["immutable"](
        op,
        "export_meta",
        "id workspace_id",
        retain=True,
    )
    op.execute(
        "CREATE TRIGGER export_meta_generation_monotonic BEFORE UPDATE ON export_meta "
        "WHEN NEW.workspace_generation < OLD.workspace_generation "
        "OR NEW.revision != OLD.revision + 1 "
        "BEGIN SELECT RAISE(ABORT, 'invalid export meta transition'); END"
    )
    helpers["immutable"](
        op,
        "export_operations",
        "operation_id workspace_id workspace_generation initiating_member_id "
        "authority_revision request_key_fingerprint selection_digest contract_digest "
        "accepted_version coverage_scope created_at",
        retain=False,
    )
    op.execute(
        "CREATE TRIGGER export_operations_revision_monotonic BEFORE UPDATE ON export_operations "
        "WHEN NEW.revision != OLD.revision + 1 "
        "BEGIN SELECT RAISE(ABORT, 'invalid export revision transition'); END"
    )
    op.execute(
        "CREATE TRIGGER export_operations_terminal_immutable BEFORE UPDATE ON export_operations "
        "WHEN OLD.lifecycle_state IN ('complete','partial','canceled','failed','interrupted') "
        "AND ("
        "NEW.lifecycle_state != OLD.lifecycle_state "
        "OR NEW.started_at IS NOT OLD.started_at "
        "OR NEW.snapshot_at_utc IS NOT OLD.snapshot_at_utc "
        "OR NEW.completed_at IS NOT OLD.completed_at "
        "OR NEW.package_bytes IS NOT OLD.package_bytes "
        "OR NEW.total_rows IS NOT OLD.total_rows "
        "OR NEW.included_dataset_count != OLD.included_dataset_count "
        "OR NEW.failed_dataset_count != OLD.failed_dataset_count "
        "OR NEW.skipped_dataset_count != OLD.skipped_dataset_count "
        "OR NEW.warning_count != OLD.warning_count "
        "OR NEW.artifact_handle IS NOT OLD.artifact_handle"
        ") BEGIN SELECT RAISE(ABORT, 'terminal export operation is immutable'); END"
    )
    op.execute(
        "CREATE TRIGGER export_operations_job_transitions BEFORE UPDATE ON export_operations "
        "WHEN OLD.lifecycle_state != NEW.lifecycle_state AND NOT ("
        "(OLD.lifecycle_state='queued' "
        "AND NEW.lifecycle_state IN ('generating','canceling','canceled','failed','interrupted')) "
        "OR (OLD.lifecycle_state='generating' "
        "AND NEW.lifecycle_state IN ('validating','canceling','failed','interrupted')) "
        "OR (OLD.lifecycle_state='validating' "
        "AND NEW.lifecycle_state IN ('complete','partial','canceling','failed','interrupted')) "
        "OR (OLD.lifecycle_state='canceling' "
        "AND NEW.lifecycle_state IN ('canceled','failed','interrupted'))"
        ") BEGIN SELECT RAISE(ABORT, 'invalid export lifecycle transition'); END"
    )
    op.execute(
        "CREATE TRIGGER export_operations_artifact_transitions BEFORE UPDATE ON export_operations "
        "WHEN OLD.artifact_state != NEW.artifact_state AND NOT ("
        "(OLD.artifact_state='none' AND NEW.artifact_state='available') "
        "OR (OLD.artifact_state='available' "
        "AND NEW.artifact_state IN ('expired','deleted','invalidated','unavailable')) "
        "OR (OLD.artifact_state IN ('expired','invalidated','unavailable') "
        "AND NEW.artifact_state='deleted')"
        ") BEGIN SELECT RAISE(ABORT, 'invalid export artifact transition'); END"
    )
    op.execute(
        "CREATE TRIGGER export_operations_expiry_immutable BEFORE UPDATE ON export_operations "
        "WHEN OLD.expires_at IS NOT NULL AND NEW.expires_at IS NOT OLD.expires_at "
        "BEGIN SELECT RAISE(ABORT, 'export artifact expiry is absolute'); END"
    )
    op.execute(
        "CREATE TRIGGER export_operations_protect_delete BEFORE DELETE ON export_operations "
        "WHEN OLD.legal_hold = 1 "
        "OR OLD.lifecycle_state IN ('queued','generating','validating','canceling') "
        "OR OLD.artifact_state = 'available' "
        "OR OLD.reserved_bytes > 0 "
        "BEGIN SELECT RAISE(ABORT, 'export operation protected from deletion'); END"
    )
    op.execute(
        "CREATE TRIGGER export_datasets_freeze_on_terminal BEFORE UPDATE ON export_datasets "
        "WHEN EXISTS ("
        "SELECT 1 FROM export_operations op "
        "WHERE op.operation_id = OLD.operation_id "
        "AND op.lifecycle_state IN ('complete','partial','canceled','failed','interrupted')"
        ") BEGIN SELECT RAISE(ABORT, 'terminal export datasets are immutable'); END"
    )
    op.execute(
        "CREATE TRIGGER export_datasets_no_replace BEFORE INSERT ON export_datasets "
        "WHEN EXISTS ("
        "SELECT 1 FROM export_datasets d "
        "WHERE d.operation_id = NEW.operation_id AND d.dataset_key = NEW.dataset_key"
        ") BEGIN SELECT RAISE(ABORT, 'retained export dataset identity'); END"
    )
    op.execute(
        "CREATE TRIGGER export_datasets_no_insert_on_terminal BEFORE INSERT ON export_datasets "
        "WHEN EXISTS ("
        "SELECT 1 FROM export_operations op "
        "WHERE op.operation_id = NEW.operation_id "
        "AND op.lifecycle_state IN ('complete','partial','canceled','failed','interrupted')"
        ") BEGIN SELECT RAISE(ABORT, 'terminal export datasets are immutable'); END"
    )
    op.execute(
        "CREATE TRIGGER export_datasets_protect_delete BEFORE DELETE ON export_datasets "
        "WHEN EXISTS ("
        "SELECT 1 FROM export_operations op "
        "WHERE op.operation_id = OLD.operation_id "
        "AND (op.legal_hold = 1 "
        "OR op.lifecycle_state IN ('queued','generating','validating','canceling') "
        "OR op.artifact_state = 'available' "
        "OR op.reserved_bytes > 0)"
        ") BEGIN SELECT RAISE(ABORT, 'export datasets protected from deletion'); END"
    )
    helpers["immutable"](op, "export_events", retain=False)
    op.execute(
        "CREATE TRIGGER export_events_protect_held_delete BEFORE DELETE ON export_events "
        "WHEN OLD.operation_id IS NOT NULL AND EXISTS ("
        "SELECT 1 FROM export_operations op WHERE op.operation_id = OLD.operation_id"
        ") BEGIN SELECT RAISE(ABORT, 'export audit retained with operation'); END"
    )
    helpers["immutable"](
        op,
        "export_transient_results",
        "operation_id artifact_handle artifact_sha256 created_at expires_at",
        retain=False,
    )
