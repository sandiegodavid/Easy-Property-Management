"""Exact Provider command schema and retained profile revision history."""

import json
from dataclasses import asdict

from sqlalchemy import inspect, text

from app.platform.command_history import (
    canonical_uuid as _uuid,
    canonical_utc as _utc,
    profile_timestamps,
    receipt_payload,
    validate_receipt_schema,
)

from app.modules.parties.application.service import PartyCreateCommand, ContactMethodCommand
from app.modules.parties.domain.official_ids import official_ids, official_ids_from_api, stored_ids
from app.modules.vendors.domain.official_ids import ProviderOfficialId
from app.modules.vendors.application.commands import (
    ProviderCommand,
    canonical,
    fingerprint,
    receipt_audit,
    CHILD_ACTIONS,
    ASSIGNMENT_ACTIONS,
)
from app.modules.vendors.application.errors import ProviderError
from app.modules.vendors.application.service import (
    ProviderProfileCommand,
    ProviderProfilePatchCommand,
    ServiceCommand,
    ServiceAreaCommand,
    WorkHistoryCommand,
    ReferenceCommand,
)
from app.modules.vendors.domain.models import ProviderProfile
from app.modules.vendors.infrastructure.sqlalchemy_models import (
    ProviderCommandOperationModel,
    ProviderProfileModel,
    PROVIDER_COMMAND_TRIGGERS,
    ProviderCategoryCommandOperationModel,
    CATEGORY_COMMAND_TRIGGERS,
)
from app.platform.migration_errors import MigrationSchemaError


def validate_commands(connection):
    try:
        _schema(connection)
        _schema(
            connection, ProviderCategoryCommandOperationModel.__table__, CATEGORY_COMMAND_TRIGGERS
        )
        _data(connection)
    except (ValueError, KeyError, TypeError, ProviderError) as error:
        raise MigrationSchemaError(f"Provider command history is incompatible: {error}") from error


def _schema(
    connection,
    table=ProviderCommandOperationModel.__table__,
    expected_triggers=PROVIDER_COMMAND_TRIGGERS,
):
    inspector = inspect(connection)
    if not inspector.has_table(table.name):
        raise ValueError("Receipt table is missing.")
    profile_columns = {c["name"]: c for c in inspector.get_columns("provider_profiles")}
    if str(profile_columns["revision"]["default"]).strip("'") != "1":
        raise ValueError("Initial Provider revision differs.")
    category_columns = {c["name"]: c for c in inspector.get_columns("provider_categories")}
    if str(category_columns["revision"]["default"]).strip("'") != "1":
        raise ValueError("Initial category revision differs.")
    validate_receipt_schema(connection, table, expected_triggers, inspector=inspector)


def _data(connection):
    profiles = {
        r["party_id"]: ProviderProfile(
            **{
                **{key: value for key, value in r.items() if key != "official_ids_json"},
                "official_ids": official_ids(
                    json.loads(r["official_ids_json"]), ProviderOfficialId
                ),
            }
        )
        for r in connection.execute(ProviderProfileModel.__table__.select()).mappings()
    }
    operations = (
        connection.execute(ProviderCommandOperationModel.__table__.select().order_by(text("rowid")))
        .mappings()
        .all()
    )
    audits = connection.execute(text("SELECT * FROM audit_events ORDER BY rowid")).mappings().all()
    tips = {}
    from app.modules.vendors.infrastructure.child_command_validation import ChildHistory

    children = ChildHistory(connection, audits)
    from app.modules.vendors.infrastructure.category_command_validation import (
        AssignmentHistory,
        CategoryHistory,
    )

    categories = CategoryHistory(connection, audits)
    categories.validate()
    assignments = AssignmentHistory(connection, audits, categories)
    for row in operations:
        _validate_operation_row(row, tips, (children, assignments, audits))
    children.finish()
    assignments.finish()
    _validate_final_profiles_and_audits(profiles, tips, operations, audits)


def _validate_operation_row(row, tips, trackers):
    children, assignments, audits = trackers
    for field in ("id", "party_id", "idempotency_key", "correlation_id"):
        _uuid(row[field])
    now = _utc(row["created_at"])
    request, result = receipt_payload(row, canonical, fingerprint)
    command = ProviderCommand(
        request["action"],
        request["partyId"],
        request["expectedRevision"],
        row["idempotency_key"],
        request["payload"],
    )
    previous = tips.get(row["party_id"])
    assignment_command, child_command = _validate_receipt_envelope(command, row, result, previous)
    state = _validate_profile_snapshot(result["profile"], row, result, now)
    if child_command:
        changed = (
            assignments.validate(command, row, result, previous)
            if assignment_command
            else children.validate(command, row, result, previous)
        )
        expected = dict(previous)
        if changed:
            expected.update(updatedAt=row["created_at"], revision=previous["revision"] + 1)
        if state != expected:
            raise ValueError("Child command profile transition differs.")
    else:
        _identity(result["party"], row, now)
        _transition(command, state, previous, row["created_at"])
    _validate_operation_audits((command, row, result), (state, previous, child_command), trackers)
    tips[row["party_id"]] = state


def _validate_receipt_envelope(command, row, result, previous):
    if (
        command.action != row["action"]
        or command.expected_revision != row["expected_revision"]
        or command.party_id != (None if command.action == "create" else row["party_id"])
    ):
        raise ValueError("Receipt identity differs.")
    if command.expected_revision != (previous["revision"] if previous else 0):
        raise ValueError("Revision lineage differs.")
    assignment_command = command.action in ASSIGNMENT_ACTIONS
    child_command = command.action in CHILD_ACTIONS or assignment_command
    expected_keys = (
        {"kind", "item", "category", "profile", "revision", "operationId"}
        if assignment_command
        else (
            {"kind", "item", "profile", "revision", "operationId"}
            if child_command
            else {"party", "profile", "revision", "partyRevision", "operationId"}
        )
    )
    if (
        set(result) != expected_keys
        or result["operationId"] != row["id"]
        or type(result["revision"]) is not int
        or result["revision"] != row["resulting_revision"]
        or (
            not child_command
            and (type(result["partyRevision"]) is not int or result["partyRevision"] < 1)
        )
    ):
        raise ValueError("Receipt result differs.")
    return assignment_command, child_command


def _validate_profile_snapshot(state, row, result, now):
    if (
        set(state)
        != {
            "partyId",
            "selectionStatus",
            "selectionReason",
            "notes",
            "officialIds",
            "createdAt",
            "updatedAt",
            "archivedAt",
            "revision",
        }
        or state["partyId"] != row["party_id"]
        or type(state["revision"]) is not int
        or state["revision"] != result["revision"]
    ):
        raise ValueError("Profile snapshot differs.")
    normalized = ProviderProfileCommand(
        state["selectionStatus"],
        state["selectionReason"],
        state["notes"],
        official_ids_from_api(state["officialIds"], ProviderOfficialId),
    )
    if canonical(asdict(normalized)) != canonical(
        {
            "selection_status": state["selectionStatus"],
            "selection_reason": state["selectionReason"],
            "notes": state["notes"],
            "official_ids": stored_ids(normalized.official_ids),
        }
    ):
        raise ValueError("Profile is not normalized.")
    if [item.to_dict() for item in normalized.official_ids] != state["officialIds"]:
        raise ValueError("Official IDs are not normalized.")
    profile_timestamps(state, now)
    return state


def _validate_operation_audits(op_context, transition_context, trackers):
    command, row, result = op_context
    state, previous, child_command = transition_context
    children, assignments, audits = trackers
    events = [
        a
        for a in audits
        if a["entity_type"] == "provider_command_operation" and a["entity_id"] == row["id"]
    ]
    _receipt_event(events, row)
    history = [
        a
        for a in audits
        if a["entity_type"] == "provider_profile"
        and a["entity_id"] == row["party_id"]
        and a["correlation_id"] == row["correlation_id"]
    ]
    _profile_event(history, command, row, (state, previous, child_command))
    if command.action == "create":
        _creation_audits(command, row, result, audits)
        children.initial(row)
        assignments.initial(row)


def _validate_final_profiles_and_audits(profiles, tips, operations, audits):
    if set(profiles) != set(tips) or any(p.to_dict() != tips[key] for key, p in profiles.items()):
        raise ValueError("Current Provider differs from its receipt history.")
    allowed = {(row["party_id"], row["correlation_id"]) for row in operations}
    if any(
        a["entity_type"] == "provider_profile"
        and (a["entity_id"], a["correlation_id"]) not in allowed
        for a in audits
    ):
        raise ValueError("Provider mutation lacks its receipt.")
    receipt_ids = {row["id"] for row in operations}
    if any(
        a["entity_type"] == "provider_command_operation" and a["entity_id"] not in receipt_ids
        for a in audits
    ):
        raise ValueError("Receipt audit lacks its operation.")


def _identity(party, row, now):
    if (
        set(party) != {"id", "partyKind", "displayName", "createdAt", "updatedAt", "archivedAt"}
        or party["id"] != row["party_id"]
    ):
        raise ValueError("Identity snapshot differs.")
    if asdict(PartyCreateCommand(party["partyKind"], party["displayName"])) != {
        "party_kind": party["partyKind"],
        "display_name": party["displayName"],
    }:
        raise ValueError("Identity is not normalized.")
    if _utc(party["createdAt"]) > _utc(party["updatedAt"]) or _utc(party["updatedAt"]) > now:
        raise ValueError("Identity timestamps differ.")
    if party["archivedAt"] is not None:
        _utc(party["archivedAt"])


def _receipt_event(events, row):
    if (
        len(events) != 1
        or events[0]["action"] != "recorded"
        or events[0]["correlation_id"] != row["correlation_id"]
        or json.loads(events[0]["after_snapshot"]) != receipt_audit(row)
        or events[0]["before_snapshot"] is not None
    ):
        raise ValueError("Correlated receipt audit differs.")


def _profile_event(history, command, row, transition_context):
    state, previous, child_command = transition_context
    if state != previous:
        action = (
            "updated"
            if child_command
            else {
                "create": "created",
                "designate": "created",
                "patch": "updated",
                "archive": "archived",
                "restore": "restored",
            }[command.action]
        )
        if (
            len(history) != 1
            or history[0]["action"] != action
            or json.loads(history[0]["after_snapshot"]) != state
            or (
                json.loads(history[0]["before_snapshot"]) if history[0]["before_snapshot"] else None
            )
            != previous
            or row["resulting_revision"] != row["expected_revision"] + 1
        ):
            raise ValueError("Profile transition audit differs.")
    elif (
        history
        or (
            command.action != "patch"
            and not command.action.endswith("_update")
            and command.action not in {"assignment_archive", "assignment_restore"}
        )
        or row["resulting_revision"] != row["expected_revision"]
    ):
        raise ValueError("No-op receipt differs.")


def _transition(command, state, previous, now):
    if command.action in {"create", "designate"}:
        expected = _initial_profile_state(command, state, now)
    else:
        expected = _mutated_profile_state(command, previous, now)
    if expected != state:
        raise ValueError("Profile does not match its command.")


def _initial_profile_state(command, state, now):
    payload = command.payload
    fields = payload["profile"] if command.action == "create" else payload
    if canonical(asdict(ProviderProfileCommand(**fields))) != canonical(fields):
        raise ValueError("Initial profile command differs.")
    return {
        "partyId": state["partyId"],
        "selectionStatus": fields["selection_status"],
        "selectionReason": fields["selection_reason"],
        "notes": fields["notes"],
        "officialIds": [
            item.to_dict() for item in official_ids(fields["official_ids"], ProviderOfficialId)
        ],
        "createdAt": now,
        "updatedAt": now,
        "archivedAt": None,
        "revision": 1,
    }


def _mutated_profile_state(command, previous, now):
    if previous is None:
        raise ValueError("Missing initial receipt.")
    payload = command.payload
    expected = dict(previous)
    if command.action == "patch":
        _apply_profile_patch(expected, previous, payload)
    elif command.action == "archive":
        if payload != {"confirmed": True} or previous["archivedAt"] is not None:
            raise ValueError("Archival command differs.")
        expected["archivedAt"] = now
    else:
        if payload or previous["archivedAt"] is None:
            raise ValueError("Restore command differs.")
        expected["archivedAt"] = None
    if expected != previous:
        expected.update(updatedAt=now, revision=previous["revision"] + 1)
    return expected


def _apply_profile_patch(expected, previous, payload):
    if (
        not payload
        or not set(payload) <= {"selection_status", "selection_reason", "notes", "official_ids"}
        or previous["archivedAt"] is not None
    ):
        raise ValueError("Patch fields or lifecycle differ.")
    normalized = ProviderProfilePatchCommand(**payload)
    if any(canonical(asdict(normalized)[k]) != canonical(v) for k, v in payload.items()):
        raise ValueError("Patch is not normalized.")
    names = {
        "selection_status": "selectionStatus",
        "selection_reason": "selectionReason",
        "notes": "notes",
        "official_ids": "officialIds",
    }
    expected.update({names[k]: v for k, v in payload.items()})
    if "official_ids" in payload:
        expected["officialIds"] = [item.to_dict() for item in normalized.official_ids]


def _validate_creation_payload(payload, result):
    if (
        set(payload)
        != {
            "party",
            "profile",
            "contacts",
            "services",
            "areas",
            "work_history",
            "references",
            "category_ids",
            "confirmed_new_party",
        }
        or type(payload["confirmed_new_party"]) is not bool
        or payload["category_ids"] != sorted(set(payload["category_ids"]))
    ):
        raise ValueError("Creation payload differs.")
    for key in payload["category_ids"]:
        _uuid(key)
    if (
        asdict(PartyCreateCommand(**payload["party"])) != payload["party"]
        or result["party"]["partyKind"] != payload["party"]["party_kind"]
        or result["party"]["displayName"] != payload["party"]["display_name"]
        or result["partyRevision"] != 1
    ):
        raise ValueError("Creation identity differs.")


def _creation_audits(command, row, result, audits):
    payload = command.payload
    _validate_creation_payload(payload, result)
    events = [a for a in audits if a["correlation_id"] == row["correlation_id"]]
    party_events = [
        a for a in events if a["entity_type"] == "party" and a["entity_id"] == row["party_id"]
    ]
    if (
        len(party_events) != 1
        or party_events[0]["action"] != "created"
        or party_events[0]["before_snapshot"] is not None
        or json.loads(party_events[0]["after_snapshot"]) != {**result["party"], "revision": 1}
    ):
        raise ValueError("Creation lacks correlated Party evidence.")
    kinds = {
        "contacts": ("party_contact_method", ContactMethodCommand),
        "services": ("provider_service", ServiceCommand),
        "areas": ("provider_service_area", ServiceAreaCommand),
        "work_history": ("provider_work_history", WorkHistoryCommand),
        "references": ("provider_reference", ReferenceCommand),
    }
    for field, (entity, definition) in kinds.items():
        history = [a for a in events if a["entity_type"] == entity]
        if not isinstance(payload[field], list) or len(history) != len(payload[field]):
            raise ValueError("Initial child history differs.")
        for requested, event in zip(payload[field], history, strict=True):
            normalized = definition(
                **{k: v for k, v in requested.items() if k != "normalized_value"}
            )
            if (
                asdict(normalized) != requested
                or event["action"] != "created"
                or event["before_snapshot"] is not None
            ):
                raise ValueError("Initial child command differs.")
            after = json.loads(event["after_snapshot"])
            names = {
                "method_kind": "methodKind",
                "value": "displayValue",
                "normalized_value": "normalizedValue",
                "is_primary": "isPrimary",
                "display_name": "displayName",
                "country_code": "countryCode",
                "performed_on": "performedOn",
                "property_id": "propertyId",
                "outcome_notes": "outcomeNotes",
                "reference_name": "referenceName",
                "organization_name": "organizationName",
            }
            if (
                after["partyId"] != row["party_id"]
                or after["createdAt"] != row["created_at"]
                or after["updatedAt"] != row["created_at"]
                or after["archivedAt"] is not None
                or any(
                    after[names.get(key, key)] != value
                    for key, value in requested.items()
                    if key != "is_primary"
                )
                or (requested.get("is_primary") is True and after.get("isPrimary") is not True)
            ):
                raise ValueError("Initial child attribution differs.")
    assigned = [
        json.loads(a["after_snapshot"])
        for a in events
        if a["entity_type"] == "provider_category_assignment" and a["action"] == "created"
    ]
    if sorted(a["categoryId"] for a in assigned) != payload["category_ids"] or any(
        a["providerPartyId"] != row["party_id"] for a in assigned
    ):
        raise ValueError("Initial category history differs.")
