"""Exact structure and retained-data validation for COM-001."""

from __future__ import annotations

import json
import hashlib
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import inspect, text
from sqlalchemy.dialects import sqlite

from app.modules.communications.application.ports import CommunicationContextOperations
from app.modules.communications.application.service import (
    CommunicationCommand,
    FollowUpInput,
    LinkInput,
    ParticipantInput,
    PatchCommand,
    _canonical,
    _request,
    _utc,
)
from app.modules.communications.domain.models import Communication
from app.modules.communications.infrastructure.sqlalchemy_models import (
    CommunicationLinkModel,
    CommunicationModel,
    CommunicationOperationModel,
    CommunicationParticipantModel,
)
from app.platform.migration_errors import MigrationSchemaError

MODELS = (
    CommunicationModel,
    CommunicationParticipantModel,
    CommunicationLinkModel,
    CommunicationOperationModel,
)
OPERATION_TRIGGERS = {
    "communication_operations_no_replace": "CREATE TRIGGER communication_operations_no_replace BEFORE INSERT ON communication_operations WHEN EXISTS (SELECT 1 FROM communication_operations WHERE id = NEW.id OR idempotency_key = NEW.idempotency_key) BEGIN SELECT RAISE(ABORT, 'communication operations are immutable'); END",
    "communication_operations_no_update": "CREATE TRIGGER communication_operations_no_update BEFORE UPDATE ON communication_operations BEGIN SELECT RAISE(ABORT, 'communication operations are immutable'); END",
    "communication_operations_no_delete": "CREATE TRIGGER communication_operations_no_delete BEFORE DELETE ON communication_operations BEGIN SELECT RAISE(ABORT, 'communication operations are immutable'); END",
}


def _sql(value):
    return " ".join(str(value).replace('"', "").split()).casefold()


def _where(value):
    if value is None:
        return ""
    return (
        _sql(value.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        if hasattr(value, "compile")
        else _sql(value)
    )


def _trigger_sql(value: str) -> str:
    return " ".join(value.replace('"', "").split()).casefold()


def validate_communication_structure(connection) -> None:
    """Tier 1 DDL-only structural check for communications tables."""
    inspector = inspect(connection)
    for model in MODELS:
        _validate_comm_table(inspector, model.__table__)
    triggers = {
        name: _trigger_sql(sql)
        for name, sql in connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name NOT LIKE 'epm_closed_%' AND tbl_name = 'communication_operations'"
        )
    }
    expected_triggers = {name: _trigger_sql(sql) for name, sql in OPERATION_TRIGGERS.items()}
    if triggers != expected_triggers:
        raise MigrationSchemaError("COM-001 operation immutability triggers are incompatible.")


def _validate_comm_table(inspector, table) -> None:
    actual = {item["name"]: item for item in inspector.get_columns(table.name)}
    expected = {item.name: item for item in table.columns}
    if set(actual) != set(expected):
        raise MigrationSchemaError(f"{table.name} columns are incompatible with COM-001.")
    for name, column in expected.items():
        if str(actual[name]["type"]).upper() != str(column.type).upper() or bool(
            actual[name]["nullable"]
        ) != bool(column.nullable):
            raise MigrationSchemaError(f"{table.name}.{name} is incompatible with COM-001.")
    if {item["name"] for item in inspector.get_columns(table.name) if item["primary_key"]} != {
        item.name for item in table.primary_key.columns
    }:
        raise MigrationSchemaError(f"{table.name} primary key is incompatible with COM-001.")
    _validate_comm_table_constraints(inspector, table)


def _validate_comm_table_constraints(inspector, table) -> None:
    actual_fk = {
        (item["constrained_columns"][0], item["referred_table"], item["referred_columns"][0])
        for item in inspector.get_foreign_keys(table.name)
    }
    expected_fk = {
        (fk.parent.name, fk.column.table.name, fk.column.name)
        for column in table.columns
        for fk in column.foreign_keys
    }
    if actual_fk != expected_fk:
        raise MigrationSchemaError(f"{table.name} foreign keys are incompatible with COM-001.")
    actual_index = {
        (
            item["name"],
            tuple(item["column_names"]),
            bool(item["unique"]),
            _where(item.get("dialect_options", {}).get("sqlite_where")),
        )
        for item in inspector.get_indexes(table.name)
    }
    expected_index = {
        (
            item.name,
            tuple(column.name for column in item.columns),
            bool(item.unique),
            _where(item.dialect_options["sqlite"].get("where")),
        )
        for item in table.indexes
    }
    if actual_index != expected_index:
        raise MigrationSchemaError(f"{table.name} indexes are incompatible with COM-001.")
    if {_sql(item["sqltext"]) for item in inspector.get_check_constraints(table.name)} != {
        _sql(item.sqltext)
        for item in table.constraints
        if item.__class__.__name__ == "CheckConstraint"
    }:
        raise MigrationSchemaError(f"{table.name} checks are incompatible with COM-001.")
    actual_unique = {
        tuple(item["column_names"]) for item in inspector.get_unique_constraints(table.name)
    }
    expected_unique = {
        tuple(item.columns.keys())
        for item in table.constraints
        if item.__class__.__name__ == "UniqueConstraint"
    } | {(column.name,) for column in table.columns if column.unique}
    if actual_unique != expected_unique:
        raise MigrationSchemaError(
            f"{table.name} unique constraints are incompatible with COM-001."
        )


def validate_communication_data(
    connection, context: CommunicationContextOperations | None = None
) -> None:
    """Tier 2 row-level data and command-chain validation for communications."""
    _validate_data(connection, context)


def validate_communication_schema(
    connection, context: CommunicationContextOperations | None = None
) -> None:
    validate_communication_structure(connection)
    validate_communication_data(connection, context)


def _validate_data(connection, context: CommunicationContextOperations | None) -> None:
    if connection.execute(text("PRAGMA foreign_key_check")).first() is not None:
        raise MigrationSchemaError("COM-001 has invalid foreign-key references.")
    rows = connection.execute(text("SELECT * FROM communications")).mappings().all()
    by_id = {row["id"]: row for row in rows}
    _validate_communication_rows(rows, by_id)
    _validate_participants(connection, by_id, context)
    _validate_links(connection, by_id, context)
    operation_rows = list(
        connection.execute(text("SELECT * FROM communication_operations")).mappings()
    )
    _validate_operations(connection, operation_rows, by_id)
    _validate_operation_coverage(by_id, operation_rows)
    _validate_follow_up_audits(connection, operation_rows)
    _validate_audit_operation_coverage(connection, operation_rows)
    _validate_revisions(connection, by_id, operation_rows)


def _validate_communication_rows(rows, by_id) -> None:
    for row in rows:
        if type(row["revision"]) is not int or row["revision"] < 1:
            raise MigrationSchemaError("COM-001 communication revision is invalid.")
        try:
            UUID(row["id"])
            ZoneInfo(row["occurred_timezone"])
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise MigrationSchemaError(
                "COM-001 communication identity or time zone is invalid."
            ) from error
        _utc_timestamp(row["occurred_at_utc"], "communication occurrence")
        _utc_timestamp(row["created_at"], "communication creation")
        _utc_timestamp(row["updated_at"], "communication update")
        if row["recorded_at"] is not None:
            _utc_timestamp(row["recorded_at"], "communication recording")
        _validate_communication_lineage(row, by_id)


def _validate_communication_lineage(row, by_id) -> None:
    source = row["supersedes_communication_id"]
    child = row["superseded_by_communication_id"]
    if source:
        parent = by_id.get(source)
        if (
            parent is None
            or parent["status"] != "superseded"
            or parent["superseded_by_communication_id"] != row["id"]
        ):
            raise MigrationSchemaError("COM-001 correction lineage is invalid.")
    if child and (child not in by_id or by_id[child]["supersedes_communication_id"] != row["id"]):
        raise MigrationSchemaError("COM-001 correction lineage is invalid.")
    seen: set[str] = set()
    current = row
    while current["supersedes_communication_id"]:
        parent_id = current["supersedes_communication_id"]
        if parent_id in seen:
            raise MigrationSchemaError("COM-001 correction lineage contains a cycle.")
        seen.add(parent_id)
        current = by_id.get(parent_id)
        if current is None:
            break


def _validate_participants(
    connection, by_id, context: CommunicationContextOperations | None
) -> None:
    for row in connection.execute(text("SELECT * FROM communication_participants")).mappings():
        _validate_participant_row(connection, row, by_id, context)
    missing = connection.execute(
        text(
            "SELECT c.id FROM communications c LEFT JOIN communication_participants p ON p.communication_id=c.id GROUP BY c.id HAVING count(p.id)=0"
        )
    ).first()
    if missing:
        raise MigrationSchemaError("COM-001 communications require participants.")


def _validate_participant_row(connection, row, by_id, context) -> None:
    _uuid(row["id"], "participant")
    _uuid(row["communication_id"], "participant communication")
    _uuid(row["party_id"], "participant party")
    if row["party_contact_method_id"] is not None:
        _uuid(row["party_contact_method_id"], "participant contact")
        if (
            not isinstance(row["contact_display_snapshot"], str)
            or not row["contact_display_snapshot"].strip()
        ):
            raise MigrationSchemaError("COM-001 participant contact snapshots are inconsistent.")
    elif row["contact_display_snapshot"] is not None:
        raise MigrationSchemaError("COM-001 participant contact snapshots are inconsistent.")
    if (
        not isinstance(row["party_display_name_snapshot"], str)
        or not row["party_display_name_snapshot"].strip()
    ):
        raise MigrationSchemaError("COM-001 participant name snapshot is invalid.")
    if row["communication_id"] not in by_id:
        raise MigrationSchemaError("COM-001 participant parent is invalid.")
    if context is not None:
        try:
            context.validate_retained_participant(
                connection, row["party_id"], row["party_contact_method_id"]
            )
        except (KeyError, ValueError) as error:
            raise MigrationSchemaError("COM-001 participant reference is invalid.") from error


def _validate_links(connection, by_id, context: CommunicationContextOperations | None) -> None:
    link_rows = list(connection.execute(text("SELECT * FROM communication_links")).mappings())
    for row in link_rows:
        _uuid(row["id"], "link")
        _uuid(row["communication_id"], "link communication")
        _uuid(row["entity_id"], "link target")
        if row["communication_id"] not in by_id:
            raise MigrationSchemaError("COM-001 link parent is invalid.")
    if context is None:
        return
    try:
        context.validate_communication_task_references(connection, set(by_id))
    except (KeyError, ValueError) as error:
        raise MigrationSchemaError("COM-001 follow-up task reference is invalid.") from error
    for row in link_rows:
        _validate_link_timezone(connection, row, by_id, context)


def _validate_link_timezone(connection, row, by_id, context) -> None:
    try:
        current_zone = context.validate_retained_link(
            connection, row["entity_type"], row["entity_id"]
        )
    except (KeyError, ValueError) as error:
        raise MigrationSchemaError("COM-001 typed link target is invalid.") from error
    snapshot = row["property_timezone_snapshot"]
    if current_zone is None:
        if snapshot is not None:
            raise MigrationSchemaError(
                "COM-001 non-property links cannot retain a time-zone snapshot."
            )
        return
    if not isinstance(snapshot, str):
        raise MigrationSchemaError("COM-001 property links require a time-zone snapshot.")
    try:
        ZoneInfo(snapshot)
    except ZoneInfoNotFoundError as error:
        raise MigrationSchemaError(
            "COM-001 property link time-zone snapshot is invalid."
        ) from error
    if snapshot != by_id[row["communication_id"]]["occurred_timezone"]:
        raise MigrationSchemaError("COM-001 property link time-zone snapshot is inconsistent.")


def _validate_operations(connection, operation_rows, by_id) -> None:
    for row in operation_rows:
        _validate_operation_row(connection, row, by_id)


def _validate_operation_row(connection, row, by_id) -> None:
    _validate_receipt(connection, row, by_id)
    _uuid(row["id"], "operation")
    try:
        UUID(row["idempotency_key"])
        UUID(row["correlation_id"])
    except ValueError as error:
        raise MigrationSchemaError("COM-001 operation identity is invalid.") from error
    _utc_timestamp(row["created_at"], "operation creation")
    if len(row["request_fingerprint"]) != 64 or any(
        char not in "0123456789abcdef" for char in row["request_fingerprint"]
    ):
        raise MigrationSchemaError("COM-001 operation fingerprint is invalid.")
    target = row["target_communication_id"]
    result = row["result_communication_id"]
    follow_up_task_id = row["follow_up_task_id"]
    for value, label in (
        (target, "operation target"),
        (result, "operation result"),
        (follow_up_task_id, "operation follow-up task"),
    ):
        if value is not None:
            _uuid(value, label)
    action = row["action"]
    valid = (
        action == "created"
        and target is None
        and result in by_id
        or action in {"recorded", "patched", "discarded"}
        and target == result
        and target in by_id
        or action == "corrected"
        and target in by_id
        and result in by_id
        and target != result
        and by_id[result]["supersedes_communication_id"] == target
    )
    if not valid:
        raise MigrationSchemaError("COM-001 operation target, result, or action is invalid.")
    if row["outcome"] != "no_op" and not _has_operation_audit(
        connection, action, target, result, row["correlation_id"]
    ):
        raise MigrationSchemaError("COM-001 operation audit correlation is invalid.")


def _validate_receipt(connection, row, by_id) -> None:
    try:
        request = json.loads(row["request_json"])
        response = json.loads(row["response_json"])
        expected = row["expected_revision"]
        result_revision = row["result_revision"]
        _validate_request_identity(row, request, expected, result_revision)
        value = request["value"]
        action = row["action"]
        command = _receipt_command(action, value)
        _validate_occurrence(row, command, action, by_id, response)
        if (
            _request(action, request["target"], command, expected) != row["request_json"]
            or hashlib.sha256(row["request_json"].encode()).hexdigest()
            != row["request_fingerprint"]
        ):
            raise ValueError("fingerprint")
        core_keys = _validate_response(row, response, by_id, command)
        events = list(
            connection.execute(
                text(
                    "SELECT entity_type, entity_id, action, before_snapshot, after_snapshot FROM audit_events WHERE correlation_id = :id"
                ),
                {"id": row["correlation_id"]},
            ).mappings()
        )
        if row["outcome"] == "no_op":
            _validate_unchanged_receipt(connection, row, events, response, core_keys)
            return
        _validate_receipt_audits(row, response, by_id, events)
        _validate_child_events(response, connection)
        _validate_receipt_tasks(row, response, connection)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise MigrationSchemaError("COM-001 immutable command receipt is invalid.") from error


def _request_payload(value, *, patch):
    values = dict(value)
    if values.get("participants") is not None:
        values["participants"] = tuple(ParticipantInput(**item) for item in values["participants"])
    if values.get("links") is not None:
        values["links"] = tuple(LinkInput(**item) for item in values["links"])
    if values.get("follow_up") is not None:
        values["follow_up"] = FollowUpInput(**values["follow_up"])
    return PatchCommand(**values) if patch else CommunicationCommand(**values)


def _validate_payload_result(command, action, response, task_id):
    payload = command[0] if action == "corrected" else command
    if action not in {"recorded", "discarded"}:
        _validate_payload_fields_and_children(payload, action, response)
    if action == "corrected" and response["correctionReason"] != command[1]:
        raise ValueError("correction reason")
    _validate_result_lifecycle(payload, action, response)
    follow_up = command if action == "recorded" else getattr(payload, "follow_up", None)
    if (follow_up is None) != (task_id is None):
        raise ValueError("follow-up request")
    if follow_up is not None:
        tasks = [task for task in response["followUpTasks"] if task["id"] == task_id]
        if (
            len(tasks) != 1
            or tasks[0]["title"] != follow_up.title
            or tasks[0]["status"] != "open"
            or tasks[0].get("dueAtUtc")
            != (_utc(follow_up.due_at_utc) if follow_up.due_at_utc else None)
            or tasks[0].get("dueTimezone") != follow_up.due_timezone
        ):
            raise ValueError("follow-up result")


def _validate_payload_fields_and_children(payload, action, response):
    names = {
        "subject": "subject",
        "body": "body",
        "occurred_at_utc": "occurredAtUtc",
        "occurred_timezone": "occurredTimezone",
    }
    if action in {"created", "corrected", "patched"}:
        names.update({"direction": "direction", "channel": "channel"})
    for name, key in names.items():
        value = getattr(payload, name)
        if value is not None and response[key] != (
            _utc(value) if name == "occurred_at_utc" else value
        ):
            raise ValueError("payload result")
    for name, keys in (
        ("participants", ("partyId", "partyContactMethodId", "role")),
        ("links", ("entityType", "entityId")),
    ):
        items = getattr(payload, name)
        if items is not None:
            expected = (
                [(x.party_id, x.party_contact_method_id, x.role) for x in items]
                if name == "participants"
                else [(x.entity_type, x.entity_id) for x in items]
            )
            actual = [tuple(x.get(key) for key in keys) for x in response[name]]
            if (
                len(expected) != len(set(expected))
                or len(actual) != len(set(actual))
                or set(actual) != set(expected)
            ):
                raise ValueError("payload children")


def _validate_result_lifecycle(payload, action, response):
    if (
        action == "created"
        and response["status"] != ("recorded" if payload.record else "draft")
        or action in {"recorded", "corrected"}
        and response["status"] != "recorded"
        or action == "patched"
        and response["status"] != "draft"
        or action == "discarded"
        and response["status"] != "discarded"
    ):
        raise ValueError("result lifecycle")


def _validate_revisions(connection, by_id, operations):
    if len({row["correlation_id"] for row in operations}) != len(operations):
        raise MigrationSchemaError("COM-001 operation correlations must be unique.")
    for item_id, item in by_id.items():
        changes = sorted(
            row["expected_revision"]
            for row in operations
            if row["target_communication_id"] == item_id and row["outcome"] == "applied"
        )
        if changes != list(range(1, item["revision"])):
            raise MigrationSchemaError("COM-001 revision history is incomplete.")
        latest = connection.execute(
            text(
                "SELECT after_snapshot FROM audit_events WHERE entity_type = 'communication' AND entity_id = :id AND action IN ('created','updated','recorded','superseded','discarded')"
            ),
            {"id": item_id},
        ).scalars()
        current = Communication(**dict(item)).to_dict()
        if not any(json.loads(snapshot) == current for snapshot in latest if snapshot):
            raise MigrationSchemaError("COM-001 current state differs from revision history.")
        if (
            sum(
                row["result_communication_id"] == item_id
                and row["action"] in {"created", "corrected"}
                for row in operations
            )
            != 1
        ):
            raise MigrationSchemaError("COM-001 creation receipt is not unique.")


def _uuid(value: object, label: str) -> None:
    try:
        UUID(str(value))
    except (ValueError, TypeError, AttributeError) as error:
        raise MigrationSchemaError(f"COM-001 {label} ID is invalid.") from error


def _utc_timestamp(value: object, label: str) -> None:
    if not isinstance(value, str):
        raise MigrationSchemaError(f"COM-001 {label} timestamp is invalid.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise MigrationSchemaError(f"COM-001 {label} timestamp is invalid.") from error
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        raise MigrationSchemaError(f"COM-001 {label} timestamp must be UTC.")


def _has_operation_audit(
    connection, action: str, target: str | None, result: str | None, correlation_id: str
) -> bool:
    expected = {
        "created": ((result, "created"),),
        "recorded": ((target, "recorded"),),
        "patched": ((target, "updated"),),
        "discarded": ((target, "discarded"),),
        "corrected": ((target, "superseded"), (result, "created")),
    }[action]
    for entity_id, audit_action in expected:
        found = connection.execute(
            text(
                "SELECT 1 FROM audit_events WHERE entity_type = 'communication' "
                "AND entity_id = :entity_id AND action = :action AND correlation_id = :correlation_id"
            ),
            {"entity_id": entity_id, "action": audit_action, "correlation_id": correlation_id},
        ).first()
        if found is None:
            return False
    return True


def _validate_follow_up_audits(connection, operations) -> None:
    """A communication follow-up retains its task and parent audit records together."""
    expected = {
        (row["result_communication_id"], row["follow_up_task_id"], row["correlation_id"])
        for row in operations
        if row["follow_up_task_id"] is not None
    }
    if any(
        row["action"] == "patched" and row["follow_up_task_id"] is not None for row in operations
    ):
        raise MigrationSchemaError("COM-001 patch operations cannot create follow-up tasks.")
    task_events = (
        connection.execute(
            text(
                "SELECT entity_id, correlation_id, after_snapshot FROM audit_events WHERE entity_type = 'task' "
                "AND action = 'created' AND reason = 'communication_follow_up'"
            )
        )
        .mappings()
        .all()
    )
    parent_events = (
        connection.execute(
            text(
                "SELECT entity_id, correlation_id, after_snapshot FROM audit_events WHERE entity_type = 'communication' "
                "AND action = 'follow_up_created'"
            )
        )
        .mappings()
        .all()
    )
    task_facts = {_follow_up_task_fact(connection, event) for event in task_events}
    parent_facts = {_follow_up_parent_fact(event) for event in parent_events}
    if (
        len(task_events) != len(expected)
        or len(parent_events) != len(expected)
        or None in task_facts
        or None in parent_facts
        or task_facts != expected
        or parent_facts != expected
    ):
        raise MigrationSchemaError("COM-001 follow-up audit correlation is incomplete or invalid.")


def _follow_up_task_fact(connection, event):
    try:
        after = json.loads(event["after_snapshot"] or "{}")
        communication_id = after["relatedEntityId"]
        if after.get("relatedEntityType") != "communication":
            return None
        row = connection.execute(
            text("SELECT related_entity_type, related_entity_id FROM tasks WHERE id = :id"),
            {"id": event["entity_id"]},
        ).first()
        if row != ("communication", communication_id):
            return None
        return communication_id, event["entity_id"], event["correlation_id"]
    except KeyError, TypeError, ValueError:
        return None


def _follow_up_parent_fact(event):
    try:
        after = json.loads(event["after_snapshot"] or "{}")
        return event["entity_id"], after["taskId"], event["correlation_id"]
    except KeyError, TypeError, ValueError:
        return None


def _validate_audit_operation_coverage(connection, operations) -> None:
    """Recorded lifecycle audit events must each retain their immutable operation."""
    operation_facts = {
        (
            row["action"],
            row["target_communication_id"],
            row["result_communication_id"],
            row["correlation_id"],
        )
        for row in operations
    }
    events = connection.execute(
        text(
            "SELECT entity_id, action, correlation_id FROM audit_events WHERE entity_type = 'communication' "
            "AND action IN ('created', 'recorded', 'updated', 'superseded', 'discarded')"
        )
    ).mappings()
    for event in events:
        action = event["action"]
        correlation = event["correlation_id"]
        entity_id = event["entity_id"]
        if action == "created":
            valid = any(
                fact[0] in {"created", "corrected"}
                and fact[2] == entity_id
                and fact[3] == correlation
                for fact in operation_facts
            )
        elif action == "recorded":
            valid = any(
                (
                    fact[0] == "recorded"
                    and fact[1] == entity_id
                    and fact[2] == entity_id
                    and fact[3] == correlation
                )
                or (fact[0] == "created" and fact[2] == entity_id and fact[3] == correlation)
                for fact in operation_facts
            )
        elif action == "discarded":
            valid = ("discarded", entity_id, entity_id, correlation) in operation_facts
        elif action == "updated":
            valid = ("patched", entity_id, entity_id, correlation) in operation_facts
        else:
            valid = any(
                fact[0] == "corrected" and fact[1] == entity_id and fact[3] == correlation
                for fact in operation_facts
            )
        if not valid:
            raise MigrationSchemaError("COM-001 lifecycle audit has no immutable operation.")


def _validate_operation_coverage(by_id, operations) -> None:
    results = {
        row["result_communication_id"]
        for row in operations
        if row["action"] in {"created", "corrected"}
    }
    if set(by_id) - results:
        raise MigrationSchemaError("COM-001 communication operation history is incomplete.")


def _receipt_command(action, value):
    if action == "corrected":
        if (
            not isinstance(value, list)
            or len(value) != 2
            or not isinstance(value[1], str)
            or not 1 <= len(value[1].strip()) <= 1000
            or value[1] != value[1].strip()
        ):
            raise ValueError("correction")
        payload = _request_payload(value[0], patch=False)
        command = (payload, value[1])
    elif action == "created":
        command = _request_payload(value, patch=False)
    elif action == "patched":
        command = _request_payload(value, patch=True)
    elif action == "recorded":
        command = FollowUpInput(**value) if value is not None else None
    elif action == "discarded" and value is None:
        command = None
    else:
        raise ValueError("action")
    return command


def _validate_unchanged_receipt(connection, row, events, response, core_keys):
    expected = row["expected_revision"]
    if row["action"] != "patched" or events or row["follow_up_task_id"] is not None:
        raise ValueError("no-op audit")
    prior = (
        connection.execute(
            text(
                "SELECT response_json FROM communication_operations WHERE result_communication_id = :id AND result_revision = :revision AND outcome = 'applied'"
            ),
            {"id": response["id"], "revision": expected},
        )
        .scalars()
        .all()
    )
    if len(prior) != 1:
        raise ValueError("no-op history")
    original = json.loads(prior[0])
    if any(response[key] != original[key] for key in core_keys) or response["status"] != "draft":
        raise ValueError("no-op snapshot")
    for collection in ("participants", "links"):

        def clean(items):
            return [
                {key: value for key, value in item.items() if key != "context"} for item in items
            ]

        if clean(response[collection]) != clean(original[collection]):
            raise ValueError("no-op children")
    if response["followUpTasks"]:
        raise ValueError("draft follow-up")


def _validate_child_events(response, connection):
    for kind, collection in (
        ("communication_participant", "participants"),
        ("communication_link", "links"),
    ):
        for child in response[collection]:
            _uuid(child["id"], collection)
            if child["communicationId"] != response["id"]:
                raise ValueError("child parent")
            child_events = list(
                connection.execute(
                    text(
                        "SELECT after_snapshot FROM audit_events WHERE entity_type = :kind AND entity_id = :id AND action IN ('created','updated')"
                    ),
                    {"kind": kind, "id": child["id"]},
                ).mappings()
            )
            snapshot = {key: value for key, value in child.items() if key != "context"}
            if not any(json.loads(event["after_snapshot"]) == snapshot for event in child_events):
                raise ValueError("child snapshot")


def _validate_request_identity(row, request, expected, result_revision):
    if (
        type(expected) is not int
        or expected < 0
        or type(result_revision) is not int
        or result_revision < 1
    ):
        raise ValueError("revision")
    if request.keys() != {"action", "target", "value", "expectedRevision"}:
        raise ValueError("request shape")
    if (
        request["action"] != row["action"]
        or request["target"] != row["target_communication_id"]
        or request["expectedRevision"] != expected
    ):
        raise ValueError("request metadata")


def _validate_occurrence(row, command, action, by_id, response):
    if action in {"created", "corrected"}:
        payload = command[0] if action == "corrected" else command
        if payload.occurred_at_utc is None:
            occurrence = (
                by_id[row["target_communication_id"]]["occurred_at_utc"]
                if action == "corrected"
                else response["createdAt"]
            )
            if response["occurredAtUtc"] != occurrence:
                raise ValueError("server occurrence time")


def _validate_response(row, response, by_id, command):
    action = row["action"]
    expected = row["expected_revision"]
    result_revision = row["result_revision"]
    if _canonical(response) != row["response_json"]:
        raise ValueError("response canonicalization")
    core_keys = Communication(**dict(by_id[row["result_communication_id"]])).to_dict().keys()
    if response.keys() != set(core_keys) | {
        "participants",
        "links",
        "followUpTasks",
        "operationId",
        "outcome",
    }:
        raise ValueError("response shape")
    if type(response["revision"]) is not int or not response["participants"]:
        raise ValueError("response revision or participants")
    _validate_payload_result(command, action, response, row["follow_up_task_id"])
    if (
        response["operationId"] != row["id"]
        or response["id"] != row["result_communication_id"]
        or response["revision"] != result_revision
        or response["outcome"] != row["outcome"]
    ):
        raise ValueError("response identity")
    if row["outcome"] not in {"applied", "no_op"}:
        raise ValueError("outcome")
    if action == "created" and expected != 0 or action != "created" and expected < 1:
        raise ValueError("expected revision")
    predicted = (
        1 if action in {"created", "corrected"} else expected + (row["outcome"] == "applied")
    )
    if predicted != result_revision or result_revision > by_id[response["id"]]["revision"]:
        raise ValueError("result revision")
    return core_keys


def _validate_receipt_audits(row, response, by_id, events):
    action = row["action"]
    expected = row["expected_revision"]
    result_action = {
        "created": "created",
        "corrected": "created",
        "recorded": "recorded",
        "patched": "updated",
        "discarded": "discarded",
    }[action]
    matching = [
        event
        for event in events
        if event["entity_type"] == "communication"
        and event["entity_id"] == response["id"]
        and event["action"] == result_action
    ]
    if len(matching) != 1:
        raise ValueError("result audit")
    after = json.loads(matching[0]["after_snapshot"])
    keys = Communication(**dict(by_id[response["id"]])).to_dict().keys()
    if after != {key: response[key] for key in keys}:
        raise ValueError("result snapshot")
    if (
        action in {"patched", "recorded", "discarded"}
        and json.loads(matching[0]["before_snapshot"])["revision"] != expected
    ):
        raise ValueError("before revision")
    if action == "corrected":
        source_events = [
            event
            for event in events
            if event["entity_type"] == "communication"
            and event["entity_id"] == row["target_communication_id"]
            and event["action"] == "superseded"
        ]
        if (
            len(source_events) != 1
            or json.loads(source_events[0]["before_snapshot"])["revision"] != expected
            or json.loads(source_events[0]["after_snapshot"])["revision"] != expected + 1
        ):
            raise ValueError("correction revision")


def _validate_receipt_tasks(row, response, connection):
    task_id = row["follow_up_task_id"]
    if task_id is not None and task_id not in {task["id"] for task in response["followUpTasks"]}:
        raise ValueError("follow-up receipt")
    for task in response["followUpTasks"]:
        task_events = connection.execute(
            text(
                "SELECT after_snapshot FROM audit_events WHERE entity_type = 'task' AND entity_id = :id"
            ),
            {"id": task["id"]},
        ).scalars()
        if not any(
            all(json.loads(snapshot).get(key) == value for key, value in task.items())
            for snapshot in task_events
            if snapshot
        ):
            raise ValueError("follow-up snapshot")
