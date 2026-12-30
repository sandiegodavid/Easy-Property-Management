"""Exact OPS schema and correlated portable mutation history."""

import json
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import CheckConstraint, UniqueConstraint, inspect, select, text

from app.modules.operator.application.recovery_schemas import validate_payload
from app.modules.operator.application.ports import RecoveryBinding
from app.modules.operator.application.command_forms import COMMAND_SCHEMAS, source_owns_fingerprint
from app.modules.operator.application.coverage_models import (
    CoverageReview,
    CoverageResult,
    review_audit_snapshot,
)
from app.platform.coverage import CoverageSubject
from app.modules.operator.application.recovery_results import receipt_projection
from collections.abc import Mapping
from app.modules.operator.domain.models import (
    MAX_ACTIVE_RECOVERY,
    MAX_ACTIVE_RECOVERY_PER_MEMBER,
    MAX_ACTIVE_RECOVERY_WORKSPACE,
    Preferences,
    audit_metadata,
    canonical,
    fingerprint,
    identifier,
    source_identifier,
    utc,
)
from app.modules.operator.infrastructure.sqlalchemy_models import (
    MODELS,
    APPEND_ONLY,
    OperatorOperationModel,
    OperatorRecoveryModel,
    OperatorPreferenceModel,
    OperatorCoverageReviewModel,
    WorkspaceMemberProfileModel,
    trigger_sql,
)
from app.platform.migration_errors import MigrationSchemaError


def normalized(value):
    return "".join(str(value).lower().split())


def validate_operator_structure(connection):
    """Tier 1 DDL-only structural check for operator tables."""
    inspector = inspect(connection)
    for model in MODELS:
        table = model.__table__
        columns = inspector.get_columns(table.name)
        if {c["name"] for c in columns} != set(table.c.keys()) or any(
            str(c["type"]) != str(table.c[c["name"]].type)
            or (not c["primary_key"] and c["nullable"] != table.c[c["name"]].nullable)
            for c in columns
        ):
            raise MigrationSchemaError("Operator columns are incompatible.")
        expected_pk = [column.name for column in table.primary_key.columns]
        if inspector.get_pk_constraint(table.name)["constrained_columns"] != expected_pk:
            raise MigrationSchemaError("Operator primary key is incompatible.")
        checks = {normalized(c["sqltext"]) for c in inspector.get_check_constraints(table.name)}
        if checks != {
            normalized(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
        }:
            raise MigrationSchemaError("Operator checks are incompatible.")
        uniques = {tuple(c["column_names"]) for c in inspector.get_unique_constraints(table.name)}
        if uniques != {
            tuple(c.name for c in constraint.columns)
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        }:
            raise MigrationSchemaError("Operator uniqueness is incompatible.")
        indexes = {
            (c["name"], tuple(c["column_names"]), bool(c["unique"]))
            for c in inspector.get_indexes(table.name)
        }
        if indexes != {
            (c.name, tuple(col.name for col in c.columns), bool(c.unique)) for c in table.indexes
        }:
            raise MigrationSchemaError("Operator indexes are incompatible.")
        foreign = {
            (tuple(c["constrained_columns"]), c["referred_table"], tuple(c["referred_columns"]))
            for c in inspector.get_foreign_keys(table.name)
        }
        if foreign != {
            ((fk.parent.name,), fk.column.table.name, (fk.column.name,))
            for fk in table.foreign_keys
        }:
            raise MigrationSchemaError("Operator references are incompatible.")
        triggers = dict(
            connection.execute(
                text(
                    "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name NOT LIKE 'epm_closed_%' AND tbl_name=:name"
                ),
                {"name": table.name},
            ).all()
        )
        expected = (
            {
                f"{table.name}_no_{action.lower()}": normalized(trigger_sql(table.name, action))
                for action in ("UPDATE", "DELETE")
            }
            if table.name in APPEND_ONLY
            else {}
        )
        if {name: normalized(sql) for name, sql in triggers.items()} != expected:
            raise MigrationSchemaError("Operator history immutability is incompatible.")


def validate_operator_preferences_data(connection):
    """Tier 1 workspace/member preferences validation needed by bootstrap."""
    try:
        preferences = connection.execute(select(OperatorPreferenceModel.__table__)).mappings().all()
        _validate_preferences(preferences)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError("Retained Operator preferences are invalid.") from error


def validate_workspace_member_profiles_data(connection):
    """Tier 1 non-secret member display profile validation."""
    try:
        rows = connection.execute(select(WorkspaceMemberProfileModel.__table__)).mappings().all()
        _validate_member_profiles(rows)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError("Retained workspace member profiles are invalid.") from error


def validate_recovery_row_invariants(row):
    identifier(row["id"])
    if row["owner_member_id"] is not None:
        identifier(row["owner_member_id"])
    if row["status"] == "quarantined":
        if not isinstance(json.loads(row["payload_json"]), dict):
            raise ValueError("Quarantined recovery payload must be a JSON object.")
        return
    payload = portable_json(row["payload_json"])
    if validate_payload(row["form_key"], row["schema_version"], payload) != payload:
        raise ValueError("Recovery payload is not normalized.")
    if row["source_id"] is not None:
        source_identifier(row["source_kind"], row["source_id"])
    _validate_recovery_attempt(row)
    if utc(row["expires_at"]) != utc(row["saved_at"]) + timedelta(days=30):
        raise ValueError("Invalid acknowledged expiry.")


def _check_recovery_capacity(recovery: Mapping[str, Mapping]) -> None:
    total = 0
    standalone = 0
    by_member: dict[str, int] = {}
    for row in recovery.values():
        validate_recovery_row_invariants(row)
        if row["status"] not in {"active", "outcome_unknown"}:
            continue
        total += 1
        owner = row["owner_member_id"]
        if owner is None:
            standalone += 1
        else:
            by_member[owner] = by_member.get(owner, 0) + 1
    if (
        total > MAX_ACTIVE_RECOVERY_WORKSPACE
        or standalone > MAX_ACTIVE_RECOVERY
        or any(count > MAX_ACTIVE_RECOVERY_PER_MEMBER for count in by_member.values())
    ):
        raise ValueError("Recovery capacity exceeded.")


def validate_operator_recovery_data(connection):
    """Tier 2 row-level recovery and operation-chain validation."""
    try:
        preferences = connection.execute(select(OperatorPreferenceModel.__table__)).mappings().all()
        recovery = {
            row["id"]: row
            for row in connection.execute(select(OperatorRecoveryModel.__table__)).mappings()
        }
        _check_recovery_capacity(recovery)
        _validate_operations(connection, preferences, recovery)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError("Retained Operator recovery data is invalid.") from error


def validate_operator_coverage_data(connection):
    """Tier 2 row-level coverage review validation."""
    try:
        _validate_coverage_reviews(connection)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError("Retained Operator coverage data is invalid.") from error


def portable_json(value):
    parsed = json.loads(value)
    if not isinstance(parsed, dict) or canonical(parsed) != value:
        raise ValueError("Noncanonical operator record.")
    return parsed


def validate_command_recovery_row(connection, row, bindings: Mapping[str, RecoveryBinding]):
    if row["status"] == "quarantined":
        return
    binding = bindings.get(row["form_key"])
    if binding is None:
        return
    payload = portable_json(row["payload_json"])
    _validate_command_identity(row, binding)
    if row["attempt_key"] is not None:
        if binding.fingerprint_payload is not None:
            payload = binding.fingerprint_payload(connection, row["source_id"], payload)
        calculated = binding.fingerprint(row["source_id"], payload, row["attempt_key"])
        if calculated != row["request_fingerprint"]:
            raise ValueError("Recovery attempt no longer matches its saved command.")
    if row["receipt_json"] is not None:
        receipt = portable_json(row["receipt_json"])
        outcome = binding.reader.outcome(connection, row["attempt_key"], family=binding.family)
        if (
            outcome is None
            or receipt != receipt_projection(outcome, binding.result_kind, row["attempt_key"])
            or outcome.action != binding.receipt_action
            or outcome.request_fingerprint != row["request_fingerprint"]
            or (binding.source_kind is not None and outcome.source_id != row["source_id"])
        ):
            raise ValueError("Reconciled recovery lost its original owning receipt.")


def validate_command_recovery(connection, bindings: Mapping[str, RecoveryBinding]):
    """Historical evidence: never apply today's lifecycle/revision to an old attempt."""
    if set(bindings) != set(COMMAND_SCHEMAS):
        raise MigrationSchemaError("Operator recovery binding registry is incomplete.")
    try:
        rows = connection.execute(
            select(OperatorRecoveryModel.__table__).where(
                OperatorRecoveryModel.form_key.in_(tuple(bindings))
            )
        ).mappings()
        for row in rows:
            validate_command_recovery_row(connection, row, bindings)
    except (ValueError, TypeError, KeyError) as error:
        raise MigrationSchemaError("Retained command recovery evidence is invalid.") from error


def validate_coverage_targets(connection, portfolio):
    """Retained target existence through its source owner, never OPS foreign SQL."""
    for row in connection.execute(select(OperatorCoverageReviewModel.__table__)).mappings():
        subject = CoverageSubject(row["subject_kind"], row["subject_id"])
        if portfolio.location(connection, subject, as_of=utc(row["created_at"])) is None:
            raise MigrationSchemaError("Retained coverage target is missing.")


RECOVERY_FIELDS = {
    "id": "id",
    "formKey": "form_key",
    "schemaVersion": "schema_version",
    "revision": "revision",
    "status": "status",
    "sourceKind": "source_kind",
    "sourceId": "source_id",
    "baseSourceRevision": "base_source_revision",
    "attemptKey": "attempt_key",
    "requestFingerprint": "request_fingerprint",
    "savedAt": "saved_at",
    "expiresAt": "expires_at",
}
SHA256_LENGTH = 64
RECOVERY_PRIVATE_FIELDS = {"payload", "receipt", "attemptKey", "requestFingerprint"}


def validate_operator_data(connection):
    try:
        preferences = connection.execute(select(OperatorPreferenceModel.__table__)).mappings().all()
        profiles = (
            connection.execute(select(WorkspaceMemberProfileModel.__table__)).mappings().all()
        )
        recovery = {
            row["id"]: row
            for row in connection.execute(select(OperatorRecoveryModel.__table__)).mappings()
        }
        _validate_preferences(preferences)
        _validate_member_profiles(profiles)
        _check_recovery_capacity(recovery)
        _validate_operations(connection, preferences, recovery)
        _validate_coverage_reviews(connection)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError("Retained Operator data is invalid.") from error


def _validate_coverage_reviews(connection):
    events = {
        row["entity_id"]: row
        for row in connection.execute(
            text(
                "SELECT * FROM audit_events WHERE entity_type='operator_coverage_review' "
                "ORDER BY rowid"
            )
        ).mappings()
    }
    count = connection.execute(
        text("SELECT count(*) FROM audit_events WHERE entity_type='operator_coverage_review'")
    ).scalar_one()
    if count != len(events):
        raise ValueError("Duplicate coverage audit.")
    for row in connection.execute(select(OperatorCoverageReviewModel.__table__)).mappings():
        for key in ("id", "subject_id", "idempotency_key", "correlation_id"):
            identifier(row[key])
        utc(row["created_at"])
        request = portable_json(row["request_json"])
        command = CoverageReview.model_validate(
            {**request, "idempotency_key": row["idempotency_key"]}
        )
        if (
            command.model_dump(mode="json", exclude={"idempotency_key"}) != request
            or fingerprint(request) != row["request_fingerprint"]
        ):
            raise ValueError("Coverage request was rewritten.")
        for stored, requested in (
            ("subject_kind", "subject_kind"),
            ("subject_id", "subject_id"),
            ("area", "area"),
            ("evidence_revision", "expected_evidence_revision"),
            ("basis", "basis"),
            ("next_review_on", "next_review_on"),
        ):
            if row[stored] != request[requested]:
                raise ValueError("Coverage decision differs from its command.")
        if row["reason"] != command.reason.strip():
            raise ValueError("Review reason differs from its command.")
        result = portable_json(row["result_json"])
        CoverageResult.model_validate(result)
        _validate_coverage_result(row, command, result)
        event = events.pop(row["id"], None)
        expected = review_audit_snapshot(row, result)
        if (
            event is None
            or event["action"] != "recorded"
            or event["actor_kind"] not in {"local_operator", "hosted_operator"}
            or event["correlation_id"] != row["correlation_id"]
            or event["occurred_at"] != row["created_at"]
            or event["before_snapshot"] is not None
            or json.loads(event["after_snapshot"]) != expected
        ):
            raise ValueError("Coverage audit evidence is incomplete.")
    if events:
        raise ValueError("Coverage audit lost its decision.")


def _validate_operations(connection, preferences, recovery):
    operations = (
        connection.execute(
            select(OperatorOperationModel.__table__).order_by(
                OperatorOperationModel.created_at, OperatorOperationModel.id
            )
        )
        .mappings()
        .all()
    )
    audit_rows = (
        connection.execute(
            text(
                "SELECT * FROM audit_events WHERE entity_type IN "
                "('operator_operation','operator_preferences','operator_recovery',"
                "'operator_coverage_review') ORDER BY rowid"
            )
        )
        .mappings()
        .all()
    )
    audit_by_operation, mutations = _operation_audits(audit_rows)
    revisions = {}
    latest = {}
    recovery_history = {}
    closures = {
        (row["recovery_id"], row["attempt_key"]): row
        for row in connection.execute(text("SELECT * FROM command_attempt_fences")).mappings()
    }
    for row in operations:
        _validate_single_operation(
            row,
            (preferences, recovery, closures),
            (audit_by_operation, mutations),
            (revisions, latest, recovery_history),
        )
    if closures:
        raise ValueError("Command closure lost its recovery history.")
    if audit_by_operation:
        raise ValueError("Operator audit lost its receipt.")
    for values in revisions.values():
        if sorted(values) != list(range(len(values))):
            raise ValueError("Operator revision history is incomplete.")
    for entity_id, history in recovery_history.items():
        current_row = recovery.get(entity_id)
        _validate_recovery_history(
            history,
            is_quarantined=current_row is not None and current_row["status"] == "quarantined",
        )
    _validate_latest_results(preferences, recovery, latest)


def _consume_operation_fence(row, request, result, closures):
    kind = request.get("kind")
    if kind == "recovery_returned":
        attempt_key = request["attemptKey"]
        request_fingerprint = request["requestFingerprint"]
    elif kind == "recovery_quarantined" and request.get("closedAttemptKey") is not None:
        attempt_key = request["closedAttemptKey"]
        request_fingerprint = request["closedRequestFingerprint"]
    else:
        return
    fence = closures.pop((row["entity_id"], attempt_key), None)
    if (
        fence is None
        or fence["recovery_id"] != row["entity_id"]
        or fence["form_key"] != result["formKey"]
        or fence["request_fingerprint"] != request_fingerprint
    ):
        raise ValueError("Returned input lost its durable command closure.")


def _validate_single_operation(row, state_bundle, audit_bundle, trackers):
    preferences, recovery, closures = state_bundle
    audit_by_operation, mutations = audit_bundle
    revisions, latest, recovery_history = trackers
    for key in ("id", "idempotency_key", "correlation_id"):
        identifier(row[key])
    utc(row["created_at"])
    request, result = portable_json(row["request_json"]), portable_json(row["result_json"])
    current_row = (
        recovery.get(row["entity_id"]) if row["entity_type"] == "operator_recovery" else None
    )
    is_quarantined = current_row is not None and current_row["status"] == "quarantined"
    _validate_request_result(row, request, result, is_quarantined=is_quarantined)
    _consume_operation_fence(row, request, result, closures)
    _validate_operation_result(row, request, result, recovery, preferences)
    entity = (row["entity_type"], row["entity_id"])
    # Creation-time ties are ordered by the revision, not random operation UUIDs.
    revisions.setdefault(entity, []).append(row["expected_revision"])
    if entity not in latest or latest[entity]["resulting_revision"] < row["resulting_revision"]:
        latest[entity] = row
    change = _validate_operation_audit(row, request, result, audit_by_operation, mutations)
    if row["entity_type"] == "operator_recovery":
        recovery_history.setdefault(row["entity_id"], []).append((row, request, result, change))


def _validate_recovery_history(history, *, is_quarantined=False):
    previous = None
    for row, request, result, change in sorted(
        history, key=lambda item: item[0]["resulting_revision"]
    ):
        state = {key: result[key] for key in (*RECOVERY_FIELDS, "payload", "receipt")}
        before = json.loads(change["before_snapshot"]) if change["before_snapshot"] else None
        _validate_history_before(request, state, previous, before)
        if not is_quarantined:
            if (
                validate_payload(state["formKey"], state["schemaVersion"], state["payload"])
                != state["payload"]
            ):
                raise ValueError("Invalid historical recovery payload.")
            if utc(state["expiresAt"]) != utc(state["savedAt"]) + timedelta(days=30):
                raise ValueError("Invalid historical recovery expiry.")
        _validate_history_transition(row, request, state, previous)
        previous = state


def _validate_history_before(request, state, previous, before):
    if request["kind"] == "recovery_quarantined":
        if (
            previous is None
            or not isinstance(before, dict)
            or before.get("id") != state["id"]
            or before.get("revision") != previous["revision"]
        ):
            raise ValueError("Quarantined recovery lost its recorded predecessor.")
        return
    expected_before = (
        {key: value for key, value in previous.items() if key not in RECOVERY_PRIVATE_FIELDS}
        if previous is not None
        else None
    )
    if before != expected_before:
        raise ValueError("Recovery mutation does not follow its recorded predecessor.")


def _validate_terminal_recovery_result(row, request, result):
    status = {
        "discarded": "discarded",
        "reconciled": "reconciled",
        "expired": "expired",
        "quarantined": "quarantined",
    }[row["action"]]
    if result["status"] != status:
        raise ValueError("Recovery transition differs from its receipt.")
    if request["kind"] == "recovery_quarantined" and (
        request.get("remediated") is not True
        or (request.get("closedAttemptKey") is None)
        != (request.get("closedRequestFingerprint") is None)
    ):
        raise ValueError("Invalid quarantined recovery command metadata.")


def _validate_request_result(row, request, result, *, is_quarantined=False):
    kinds = {
        "preferences": "updated",
        "recovery_save": "saved",
        "recovery_attempt": "saved",
        "recovery_returned": "saved",
        "recovery_discarded": "discarded",
        "recovery_reconciled": "reconciled",
        "recovery_expire": "expired",
        "recovery_quarantined": "quarantined",
    }
    if kinds.get(request.get("kind")) != row["action"]:
        raise ValueError("Operation action differs from its command.")
    if row["entity_type"] == "operator_preferences":
        _validate_preference_request(row, request, result)
        return
    if request["id"] != row["entity_id"] or result["asOf"] != row["created_at"]:
        raise ValueError("Recovery result differs from its operation identity or instant.")
    if request["kind"] == "recovery_save":
        _validate_recovery_save(row, request, result, is_quarantined=is_quarantined)
    elif request["kind"] == "recovery_attempt":
        _validate_recovery_attempt_result(request, result)
    elif request["kind"] == "recovery_returned":
        if (
            result["status"] != "active"
            or result["attemptKey"] is not None
            or result["receipt"] is not None
        ):
            raise ValueError("Returned form retained a closed attempt.")
    else:
        _validate_terminal_recovery_result(row, request, result)


def _validate_recovery_attempt_result(request, result):
    if (
        result["status"] != "outcome_unknown"
        or result["attemptKey"] != request["attemptKey"]
        or (
            request["requestFingerprint"] is not None
            and result["requestFingerprint"] != request["requestFingerprint"]
        )
        or (
            request["requestFingerprint"] is None and not source_owns_fingerprint(result["formKey"])
        )
    ):
        raise ValueError("Recovery attempt differs from its receipt.")


def _validate_command_identity(row, binding):
    if row["source_kind"] != binding.source_kind:
        raise ValueError("Recovery has the wrong source kind.")
    if binding.source_kind is None:
        if row["source_id"] is not None or row["base_source_revision"] is not None:
            raise ValueError("Creation form cannot retain official source state.")
    elif (
        row["source_id"] is None
        or not isinstance(row["base_source_revision"], str)
        or not row["base_source_revision"].isdecimal()
        or str(int(row["base_source_revision"])) != row["base_source_revision"]
    ):
        raise ValueError("Recovery source revision is invalid.")


def _valid_preference_id(value: str) -> bool:
    if value == "workspace":
        return True
    try:
        identifier(value)
    except ValueError:
        return False
    return True


def _validate_preferences(preferences):
    for row in preferences:
        if not _valid_preference_id(row["id"]):
            raise ValueError("Invalid preferences scope identifier.")
        value = Preferences(
            appearance=row["appearance"],
            destination_order=json.loads(row["destination_order"]),
            hidden_destination_ids=json.loads(row["hidden_destination_ids"]),
            revision=row["revision"],
            updated_at=row["updated_at"],
        )
        if (
            value.revision < 1
            or canonical(value.destination_order) != row["destination_order"]
            or canonical(value.hidden_destination_ids) != row["hidden_destination_ids"]
        ):
            raise ValueError("Invalid preferences.")


def _validate_member_profiles(profiles):
    for row in profiles:
        identifier(row["member_id"])
        name = row["display_name"]
        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 120
            or "@" in name
            or any(ord(ch) < 32 or ord(ch) == 127 or ch in "<>" for ch in name)
        ):
            raise ValueError("Invalid workspace member display name.")
        if row["status_label"] not in {"active", "former", "legacy_operator"}:
            raise ValueError("Invalid workspace member profile status label.")
        created_at = utc(row["created_at"])
        updated_at = utc(row["updated_at"])
        if updated_at < created_at:
            raise ValueError("Member profile updated_at cannot predate created_at.")
        if row["status_label"] == "former":
            if row["archived_at"] is None or utc(row["archived_at"]) < created_at:
                raise ValueError("Former member profile requires valid archived_at.")
        elif row["archived_at"] is not None:
            raise ValueError("Active or legacy member profile cannot have archived_at.")


def _validate_coverage_result(row, command, result):
    if (
        result["effectiveLocalDate"]
        != utc(row["created_at"]).astimezone(ZoneInfo(row["time_zone"])).date().isoformat()
    ):
        raise ValueError("Coverage result lost its property-local date.")
    if any(
        result[key] != row[stored]
        for key, stored in (
            ("operationId", "id"),
            ("subjectKind", "subject_kind"),
            ("subjectId", "subject_id"),
            ("area", "area"),
            ("evidenceRevision", "evidence_revision"),
            ("asOf", "created_at"),
            ("lastManualReviewAt", "created_at"),
        )
    ):
        raise ValueError("Coverage replay result differs from decision.")
    if command.basis == "not_applicable" and result["state"] != "not_applicable":
        raise ValueError("Invalid historical non-applicability.")
    if row["next_review_on"] and date.fromisoformat(row["next_review_on"]) <= date.fromisoformat(
        result["effectiveLocalDate"]
    ):
        raise ValueError("Invalid review date.")


def _operation_audits(audit_rows):
    audit_by_operation = {}
    mutations = {}
    for event in audit_rows:
        key = (event["entity_type"], event["entity_id"], event["correlation_id"], event["action"])
        if key in mutations:
            raise ValueError("Duplicate operator audit evidence.")
        mutations[key] = event
        if event["entity_type"] == "operator_operation":
            if event["entity_id"] in audit_by_operation:
                raise ValueError("Duplicate receipt audit.")
            audit_by_operation[event["entity_id"]] = event
    return audit_by_operation, mutations


def _validate_operation_result(row, request, result, recovery, preferences):
    preference_ids = {pref["id"] for pref in preferences}
    if row["entity_type"] == "operator_recovery":
        if (
            row["entity_id"] not in recovery
            or row["recovery_id"] != row["entity_id"]
            or result["id"] != row["entity_id"]
        ):
            raise ValueError("Recovery receipt lost its record.")
    elif row["entity_type"] == "operator_preferences":
        if (
            not _valid_preference_id(row["entity_id"])
            or row["entity_id"] not in preference_ids
            or row["recovery_id"] is not None
        ):
            raise ValueError("Preference receipt lost its record.")
    if (
        fingerprint(request) != row["request_fingerprint"]
        or result["operationId"] != row["id"]
        or result["revision"] != row["resulting_revision"]
    ):
        raise ValueError("Invalid operation replay evidence.")
    if request["expectedRevision"] != row["expected_revision"]:
        raise ValueError("Command revision differs from receipt.")


def _valid_operation_actor(change, request) -> bool:
    if change["actor_kind"] in {"local_operator", "hosted_operator"}:
        return True
    return (
        request.get("remediated") is True
        and request.get("kind") in {"recovery_quarantined", "recovery_reconciled"}
        and change["actor_kind"] == "system"
        and isinstance(change["actor_reference"], str)
        and change["actor_reference"].startswith("admin:")
        and len(change["actor_reference"]) > len("admin:")
    )


def _validate_operation_audit(row, request, result, audit_by_operation, mutations):
    event = audit_by_operation.pop(row["id"], None)
    if (
        event is None
        or event["action"] != "recorded"
        or event["correlation_id"] != row["correlation_id"]
        or event["occurred_at"] != row["created_at"]
    ):
        raise ValueError("Missing correlated operation audit.")
    if json.loads(event["after_snapshot"]) != {
        "entityType": row["entity_type"],
        "entityId": row["entity_id"],
        "action": row["action"],
        "revision": row["resulting_revision"],
    }:
        raise ValueError("Receipt audit was rewritten.")
    change = mutations.get(
        (row["entity_type"], row["entity_id"], row["correlation_id"], row["action"])
    )
    if (
        change is None
        or change["occurred_at"] != row["created_at"]
        or not _valid_operation_actor(change, request)
        or event["actor_kind"] != change["actor_kind"]
        or event["actor_reference"] != change["actor_reference"]
    ):
        raise ValueError("Missing correlated record mutation.")
    expected = audit_metadata(result)
    if json.loads(change["after_snapshot"]) != expected:
        raise ValueError("Mutation snapshot differs from recorded result.")
    return change


def _latest_recovery_matches(row, result) -> bool:
    if any(result[api] != row[stored] for api, stored in RECOVERY_FIELDS.items()):
        return False
    if row["status"] == "quarantined":
        receipt = json.loads(row["receipt_json"]) if row["receipt_json"] is not None else None
        return result["payload"] == json.loads(row["payload_json"]) and result["receipt"] == receipt
    return (
        canonical(result["payload"]) == row["payload_json"]
        and (canonical(result["receipt"]) if result["receipt"] is not None else None)
        == row["receipt_json"]
    )


def _validate_latest_results(preferences, recovery, latest):
    for row in preferences:
        operation = latest.get(("operator_preferences", row["id"]))
        if operation is None or operation["resulting_revision"] != row["revision"]:
            raise ValueError("Preference history is incomplete.")
        result = json.loads(operation["result_json"])
        if (
            any(
                result[api] != row[stored]
                for api, stored in (
                    ("appearance", "appearance"),
                    ("revision", "revision"),
                    ("updatedAt", "updated_at"),
                )
            )
            or canonical(result["destinationOrder"]) != row["destination_order"]
            or canonical(result["hiddenDestinationIds"]) != row["hidden_destination_ids"]
        ):
            raise ValueError("Preferences differ from recorded state.")
    for row in recovery.values():
        operation = latest.get(("operator_recovery", row["id"]))
        if operation is None or operation["resulting_revision"] != row["revision"]:
            raise ValueError("Recovery history is incomplete.")
        result = json.loads(operation["result_json"])
        if not _latest_recovery_matches(row, result):
            raise ValueError("Recovery state differs from recorded result.")


def _validate_history_transition(row, request, state, previous):
    kind = request["kind"]
    if kind == "recovery_save":
        _validate_history_save(state, previous)
        return
    if previous is None:
        raise ValueError("Recovery transition has no saved predecessor.")
    permitted = {
        "recovery_attempt": {"active"},
        "recovery_returned": {"outcome_unknown"},
        "recovery_reconciled": (
            {"outcome_unknown", "reconciled"}
            if request.get("remediated") is True
            else {"outcome_unknown"}
        ),
        "recovery_discarded": {"active", "reconciled"},
        "recovery_expire": {"active", "reconciled"},
        "recovery_quarantined": {
            "active",
            "outcome_unknown",
            "reconciled",
            "discarded",
            "expired",
        },
    }
    if previous["status"] not in permitted[kind]:
        raise ValueError("Illegal recovery lifecycle transition.")
    if kind == "recovery_quarantined":
        if state["id"] != previous["id"] or state["formKey"] != previous["formKey"]:
            raise ValueError("Quarantined recovery changed its identity.")
        return
    changed = _validate_history_transition_kind(row, request, state, previous)
    if any(state[key] != previous[key] for key in state.keys() - changed):
        raise ValueError("Recovery transition rewrote preserved evidence.")


def _validate_history_transition_kind(row, request, state, previous) -> set[str]:
    kind = request["kind"]
    changed = {"revision", "status"}
    if kind == "recovery_returned":
        changed.update(("attemptKey", "requestFingerprint", "savedAt", "expiresAt"))
        if (
            request["attemptKey"] != previous["attemptKey"]
            or request["requestFingerprint"] != previous["requestFingerprint"]
        ):
            raise ValueError("Closed attempt differs from its saved identity.")
    elif kind == "recovery_attempt":
        changed.update(("attemptKey", "requestFingerprint"))
        identifier(state["attemptKey"])
        if (
            utc(row["created_at"]) >= utc(previous["expiresAt"])
            or len(state["requestFingerprint"]) != SHA256_LENGTH
            or any(c not in "0123456789abcdef" for c in state["requestFingerprint"])
        ):
            raise ValueError("Invalid historical owning attempt.")
    elif kind == "recovery_reconciled":
        changed.add("receipt")
        if request.get("remediated") is True:
            changed.add("requestFingerprint")
        if (
            not isinstance(state["receipt"], dict)
            or state["receipt"].get("attemptKey") != previous["attemptKey"]
        ):
            raise ValueError("Reconciliation receipt differs from its owning attempt.")
    elif kind == "recovery_expire" and utc(row["created_at"]) < utc(previous["expiresAt"]):
        raise ValueError("Recovery expired before its acknowledged deadline.")
    return changed


def _validate_preference_request(row, request, result):
    if set(request) != {"kind", "value", "expectedRevision"} or request["kind"] != "preferences":
        raise ValueError("Invalid preference command.")
    value = Preferences.model_validate(request["value"])
    if (
        result["appearance"] != value.appearance
        or result["destinationOrder"] != list(value.destination_order)
        or result["hiddenDestinationIds"] != list(value.hidden_destination_ids)
        or result["updatedAt"] != row["created_at"]
    ):
        raise ValueError("Preference result differs from its request.")


def _validate_recovery_attempt(row):
    if row["attempt_key"] is not None:
        identifier(row["attempt_key"])
        if len(row["request_fingerprint"]) != SHA256_LENGTH or any(
            c not in "0123456789abcdef" for c in row["request_fingerprint"]
        ):
            raise ValueError("Invalid owning fingerprint.")
    if row["receipt_json"] is not None:
        receipt = portable_json(row["receipt_json"])
        if receipt["attemptKey"] != row["attempt_key"]:
            raise ValueError("Receipt does not match attempt.")


def _validate_recovery_save(row, request, result, *, is_quarantined=False):
    payload = (
        request["payload"]
        if is_quarantined
        else validate_payload(request["formKey"], request["schemaVersion"], request["payload"])
    )
    for key in ("formKey", "schemaVersion", "sourceKind", "sourceId", "baseSourceRevision"):
        if request[key] != result[key]:
            raise ValueError("Recovery result differs from its source command.")
    if (
        payload != result["payload"]
        or result["savedAt"] != row["created_at"]
        or result["status"] != "active"
    ):
        raise ValueError("Recovery save does not match its acknowledgment.")


def _validate_history_save(state, previous):
    if previous is not None and (
        previous["status"] != "active" or previous["formKey"] != state["formKey"]
    ):
        raise ValueError("Recovery save cannot overwrite this predecessor.")
    if any(state[key] is not None for key in ("attemptKey", "requestFingerprint", "receipt")):
        raise ValueError("Recovery save contains unacknowledged attempt evidence.")
