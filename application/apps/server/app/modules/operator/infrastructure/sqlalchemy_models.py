"""Current greenfield OPS schema and append-only receipt/review inventory."""

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.sqlalchemy_models import LocalBase
from app.modules.operator.application.recovery_schemas import registered_schemas


_CANONICAL_UUID_SQL = (
    "length({col}) = 36 AND substr({col},9,1)='-' AND substr({col},14,1)='-' "
    "AND substr({col},19,1)='-' AND substr({col},24,1)='-' "
    "AND length(replace({col},'-',''))=32 "
    "AND replace({col},'-','') NOT GLOB '*[^0-9a-f]*'"
)


class WorkspaceMemberProfileModel(LocalBase):
    __tablename__ = "workspace_member_profiles"
    member_id: Mapped[str] = mapped_column(String, primary_key=True)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    status_label: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    archived_at: Mapped[str | None] = mapped_column(String)
    __table_args__ = (
        CheckConstraint(_CANONICAL_UUID_SQL.format(col="member_id")),
        CheckConstraint(
            "length(trim(display_name)) BETWEEN 1 AND 120 "
            "AND instr(display_name, '@') = 0 "
            "AND display_name NOT GLOB '*[' || char(1) || '-' || char(31) || char(127) || '<>]*' "
            "AND instr(display_name, char(0)) = 0"
        ),
        CheckConstraint("status_label IN ('active','former','legacy_operator')"),
        CheckConstraint(
            "(status_label = 'former' AND archived_at IS NOT NULL) "
            "OR (status_label != 'former' AND archived_at IS NULL)"
        ),
    )


class OperatorPreferenceModel(LocalBase):
    __tablename__ = "operator_preferences"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    appearance: Mapped[str] = mapped_column(String, nullable=False)
    destination_order: Mapped[str] = mapped_column(String, nullable=False)
    hidden_destination_ids: Mapped[str] = mapped_column(String, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(f"id = 'workspace' OR ({_CANONICAL_UUID_SQL.format(col='id')})"),
        CheckConstraint("appearance IN ('light','dark')"),
        CheckConstraint("json_valid(destination_order) AND json_type(destination_order) = 'array'"),
        CheckConstraint(
            "json_valid(hidden_destination_ids) AND json_type(hidden_destination_ids) = 'array'"
        ),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1"),
    )


class OperatorRecoveryModel(LocalBase):
    __tablename__ = "operator_recovery_records"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_member_id: Mapped[str | None] = mapped_column(String)
    form_key: Mapped[str] = mapped_column(String, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_kind: Mapped[str | None] = mapped_column(String)
    source_id: Mapped[str | None] = mapped_column(String)
    base_source_revision: Mapped[str | None] = mapped_column(String)
    payload_json: Mapped[str] = mapped_column(String, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    attempt_key: Mapped[str | None] = mapped_column(String)
    request_fingerprint: Mapped[str | None] = mapped_column(String)
    receipt_json: Mapped[str | None] = mapped_column(String)
    saved_at: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("length(id) = 36"),
        CheckConstraint(
            f"owner_member_id IS NULL OR ({_CANONICAL_UUID_SQL.format(col='owner_member_id')})"
        ),
        CheckConstraint(
            "form_key IN (" + ",".join(repr(key) for key in registered_schemas()) + ")"
        ),
        CheckConstraint("typeof(schema_version) = 'integer' AND schema_version >= 1"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1"),
        CheckConstraint(
            "json_valid(payload_json) AND json_type(payload_json) = 'object' AND length(cast(payload_json AS BLOB)) <= 65536"
        ),
        CheckConstraint(
            "status IN ('active','outcome_unknown','reconciled','discarded','expired','quarantined')"
        ),
        CheckConstraint(
            "(source_kind IS NULL AND source_id IS NULL AND base_source_revision IS NULL) OR (source_kind IS NOT NULL AND source_id IS NOT NULL)"
        ),
        CheckConstraint(
            "(attempt_key IS NULL AND request_fingerprint IS NULL) OR (length(attempt_key) = 36 AND length(request_fingerprint) = 64)"
        ),
        CheckConstraint(
            "status != 'outcome_unknown' OR (attempt_key IS NOT NULL AND receipt_json IS NULL)"
        ),
        CheckConstraint("status != 'reconciled' OR receipt_json IS NOT NULL"),
        CheckConstraint("receipt_json IS NULL OR json_valid(receipt_json)"),
        Index("operator_recovery_attempt", "attempt_key"),
        Index("operator_recovery_status_saved", "status", "saved_at", "id"),
        Index("operator_recovery_status_expiry", "status", "expires_at", "id"),
        Index(
            "operator_recovery_owner_status_saved",
            "owner_member_id",
            "status",
            "saved_at",
            "id",
        ),
    )


class OperatorOperationModel(LocalBase):
    __tablename__ = "operator_operations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    entity_type: Mapped[str] = mapped_column(String, nullable=False)
    entity_id: Mapped[str] = mapped_column(String, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    request_json: Mapped[str] = mapped_column(String, nullable=False)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    result_json: Mapped[str] = mapped_column(String, nullable=False)
    correlation_id: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    recovery_id: Mapped[str | None] = mapped_column(ForeignKey("operator_recovery_records.id"))
    __table_args__ = (
        CheckConstraint(
            "length(id) = 36 AND length(idempotency_key) = 36 AND length(correlation_id) = 36"
        ),
        CheckConstraint("entity_type IN ('operator_preferences','operator_recovery')"),
        CheckConstraint(
            "action IN ('updated','saved','discarded','expired','reconciled','quarantined')"
        ),
        CheckConstraint(
            "length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'"
        ),
        CheckConstraint("json_valid(request_json) AND json_type(request_json) = 'object'"),
        CheckConstraint("typeof(expected_revision) = 'integer' AND expected_revision >= 0"),
        CheckConstraint(
            "typeof(resulting_revision) = 'integer' AND resulting_revision = expected_revision + 1"
        ),
        CheckConstraint("json_valid(result_json) AND json_type(result_json) = 'object'"),
        Index("operator_operations_entity_time", "entity_type", "entity_id", "created_at"),
    )


class OperatorCoverageReviewModel(LocalBase):
    __tablename__ = "operator_coverage_reviews"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    subject_kind: Mapped[str] = mapped_column(String, nullable=False)
    subject_id: Mapped[str] = mapped_column(String, nullable=False)
    area: Mapped[str] = mapped_column(String, nullable=False)
    time_zone: Mapped[str] = mapped_column(String, nullable=False)
    evidence_revision: Mapped[str] = mapped_column(String, nullable=False)
    basis: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    next_review_on: Mapped[str | None] = mapped_column(String)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    request_json: Mapped[str] = mapped_column(String, nullable=False)
    result_json: Mapped[str] = mapped_column(String, nullable=False)
    correlation_id: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(
            "length(id) = 36 AND length(subject_id) = 36 AND length(idempotency_key) = 36 AND length(correlation_id) = 36"
        ),
        CheckConstraint(
            "(area = 'maintenance' AND subject_kind = 'property') OR (area IN ('occupancy','lease','rent','deposit') AND subject_kind = 'space')"
        ),
        CheckConstraint("basis IN ('acknowledged','not_applicable')"),
        CheckConstraint("length(trim(time_zone)) > 0"),
        CheckConstraint("length(trim(reason)) BETWEEN 1 AND 1000"),
        CheckConstraint(
            "length(evidence_revision) = 64 AND evidence_revision NOT GLOB '*[^0-9a-f]*'"
        ),
        CheckConstraint(
            "length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'"
        ),
        CheckConstraint("json_valid(request_json) AND json_type(request_json) = 'object'"),
        CheckConstraint("json_valid(result_json) AND json_type(result_json) = 'object'"),
        Index(
            "operator_coverage_subject_time",
            "subject_kind",
            "subject_id",
            "area",
            "created_at",
            "id",
        ),
    )


MODELS = (
    WorkspaceMemberProfileModel,
    OperatorPreferenceModel,
    OperatorRecoveryModel,
    OperatorOperationModel,
    OperatorCoverageReviewModel,
)
APPEND_ONLY = ("operator_operations", "operator_coverage_reviews")


def trigger_sql(table, action):
    return f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'operator history is append-only'); END"
