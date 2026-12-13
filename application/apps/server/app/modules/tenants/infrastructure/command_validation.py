"""Exact Tenant command schema and retained, correlated revision history."""

from __future__ import annotations

import json
from dataclasses import asdict, replace

from app.modules.parties.application.identity_commands import canonical
from app.modules.parties.application.service import ContactMethodCommand
from app.modules.parties.domain.official_ids import official_ids, official_ids_from_api
from app.modules.tenants.application.command_specs import (
    TENANT_COMMAND_SPECS,
    TENANT_RECEIPT_ADAPTER,
)
from app.modules.tenants.application.commands import TenantCommand
from app.modules.tenants.application.errors import TenantError
from app.modules.tenants.application.service import TenantCreateCommand, TenantProfilePatchCommand
from app.modules.tenants.domain.models import TenantProfile
from app.modules.tenants.infrastructure.sqlalchemy_models import (
    TENANT_COMMAND_TRIGGERS,
    TenantCommandOperationModel,
    TenantProfileModel,
)
from app.platform.command_history import (
    ChainValidatorConfig,
    ProofContext,
    ValidationInputs,
    profile_timestamps,
    validate_command_chain,
    validate_receipt_schema,
)
from app.platform.command_history import (
    canonical_utc as _utc,
)
from app.platform.command_history import (
    canonical_uuid as _uuid,
)
from app.platform.migration_errors import MigrationSchemaError
from sqlalchemy import text


class _TenantReceiptStorage:
    def load_ordered_receipts(self, connection):
        return connection.execute(
            TenantCommandOperationModel.__table__.select().order_by(text("rowid"))
        ).mappings()


def validate_commands(connection):
    try:
        validate_receipt_schema(
            connection, TenantCommandOperationModel.__table__, TENANT_COMMAND_TRIGGERS
        )
        _data(connection)
    except (ValueError, KeyError, TypeError, TenantError) as error:
        raise MigrationSchemaError(f"Tenant command history is incompatible: {error}") from error


def _validate_request(row, request, result) -> None:
    if set(request) != {"action", "partyId", "expectedRevision", "payload"}:
        raise ValueError("Receipt payload differs.")
    command = TenantCommand(
        request["action"],
        request["partyId"],
        request["expectedRevision"],
        row["idempotency_key"],
        request["payload"],
    )
    if (
        command.action != row["action"]
        or command.expected_revision != row["expected_revision"]
        or command.party_id != (None if command.action == "create" else row["party_id"])
    ):
        raise ValueError("Receipt identity differs.")
    if (
        result["operationId"] != row["id"]
        or result["revision"] != row["resulting_revision"]
        or type(result["revision"]) is not int
    ):
        raise ValueError("Receipt result differs.")


def _validate_profile_snapshot(state, row, now) -> None:
    if (
        set(state) - {"operationId"}
        != {
            "partyId",
            "preferredContactMethodId",
            "doNotContact",
            "notes",
            "createdAt",
            "updatedAt",
            "archivedAt",
            "revision",
            "officialIds",
        }
        or state["partyId"] != row["party_id"]
        or state["revision"] != row["resulting_revision"]
        or type(state["revision"]) is not int
        or type(state["doNotContact"]) is not bool
    ):
        raise ValueError("Profile snapshot differs.")
    _uuid(state["partyId"])
    if [item.to_dict() for item in official_ids_from_api(state["officialIds"])] != state[
        "officialIds"
    ]:
        raise ValueError("Official ID snapshot differs.")
    if state["preferredContactMethodId"] is not None:
        _uuid(state["preferredContactMethodId"])
    if state["notes"] is not None and (
        not isinstance(state["notes"], str)
        or not state["notes"].strip()
        or state["notes"] != state["notes"].strip()
        or len(state["notes"]) > 4000
    ):
        raise ValueError("Notes differ.")
    profile_timestamps(state, now)


def _prove_tenant(ctx: ProofContext) -> None:
    row, request, result = ctx.row, ctx.request, ctx.response
    command = TenantCommand(
        request["action"],
        request["partyId"],
        request["expectedRevision"],
        row["idempotency_key"],
        request["payload"],
    )
    now = _utc(row["created_at"])
    state = result if command.action == "resolve_contact" else result["profile"]
    _validate_profile_snapshot(state, row, now)
    profile_state = {k: v for k, v in state.items() if k != "operationId"}
    _transition(command, result, profile_state, ctx.previous, row["created_at"])
    changed = ctx.previous != profile_state
    if changed != ctx.effective:
        raise ValueError("Effective mutation revision differs.")
    if changed:
        if ctx.after != profile_state:
            raise ValueError("Profile transition audit differs.")
        if command.action == "create":
            _creation_audits(row, result, ctx.correlated_events)


def _data(connection):
    profiles = {
        r["party_id"]: TenantProfile(
            **{
                **{k: v for k, v in r.items() if k != "official_ids_json"},
                "do_not_contact": bool(r["do_not_contact"]),
                "official_ids": official_ids(json.loads(r["official_ids_json"])),
            }
        ).to_dict()
        for r in connection.execute(TenantProfileModel.__table__.select()).mappings()
    }
    specs = {
        action: replace(spec, proof=_prove_tenant) for action, spec in TENANT_COMMAND_SPECS.items()
    }
    config = ChainValidatorConfig(
        specs=specs,
        adapter=TENANT_RECEIPT_ADAPTER,
        request_validator=_validate_request,
    )
    validate_command_chain(
        connection,
        config=config,
        storage=_TenantReceiptStorage(),
        inputs=ValidationInputs(current_states=profiles),
    )


def _creation_audits(row, result, events):
    parties = [
        a for a in events if a["entity_type"] == "party" and a["entity_id"] == row["party_id"]
    ]
    identity = {
        k: result[k]
        for k in ("id", "partyKind", "displayName", "createdAt", "updatedAt", "archivedAt")
    }
    identity["revision"] = result["partyRevision"]
    if (
        len(parties) != 1
        or parties[0]["action"] != "created"
        or parties[0]["before_snapshot"] is not None
        or json.loads(parties[0]["after_snapshot"]) != identity
    ):
        raise ValueError("Tenant creation lacks correlated Party evidence.")
    contact_events = [a for a in events if a["entity_type"] == "party_contact_method"]
    if len(contact_events) != len(result["contactMethods"]):
        raise ValueError("Initial contact audit count differs.")
    for contact in result["contactMethods"]:
        matching = [a for a in contact_events if a["entity_id"] == contact["id"]]
        normalized = ContactMethodCommand(
            contact["methodKind"], contact["displayValue"], contact["extension"], contact["label"]
        )
        if (
            len(matching) != 1
            or matching[0]["action"] != "created"
            or matching[0]["before_snapshot"] is not None
            or json.loads(matching[0]["after_snapshot"])
            != {**contact, "normalizedValue": normalized.normalized_value}
        ):
            raise ValueError("Initial contact evidence differs.")


def _transition(command, result, state, previous, now):
    payload = command.payload
    if command.action == "create":
        expected = _created_profile(payload, state, result, now)
    elif command.action == "designate":
        if set(payload) != {"notes"}:
            raise ValueError("Designation command differs.")
        expected = {
            "partyId": state["partyId"],
            "preferredContactMethodId": None,
            "notes": payload["notes"],
            "doNotContact": False,
            "createdAt": now,
            "updatedAt": now,
            "archivedAt": None,
            "revision": 1,
            "officialIds": [],
        }
    else:
        expected = _changed_profile(previous, command, payload, now)
    if state != expected:
        raise ValueError("Profile does not match the requested transition.")
    if command.action != "resolve_contact":
        _validate_tenant_result(result, state)


def _created_profile(payload, state, result, now):
    fields = dict(payload)
    fields["contacts"] = tuple(
        ContactMethodCommand(**{k: v for k, v in item.items() if k != "normalized_value"})
        for item in fields["contacts"]
    )
    normalized = asdict(TenantCreateCommand(**fields))
    if canonical(normalized) != canonical(payload):
        raise ValueError("Creation command is not normalized.")
    expected = {
        "partyId": state["partyId"],
        "preferredContactMethodId": None,
        "notes": payload["notes"],
        "doNotContact": payload["do_not_contact"],
        "createdAt": now,
        "updatedAt": now,
        "archivedAt": None,
        "revision": 1,
        "officialIds": [item.to_dict() for item in official_ids(payload["official_ids"])],
    }
    if (
        result["displayName"] != payload["display_name"]
        or result["partyKind"] != payload["party_kind"]
        or result["partyRevision"] != 1
    ):
        raise ValueError("Creation identity differs.")
    contacts = result["contactMethods"]
    if len(contacts) != len(payload["contacts"]) or any(
        c["displayValue"] != request["value"]
        or c["methodKind"] != request["method_kind"]
        or c["extension"] != request["extension"]
        or c["label"] != request["label"]
        or c["partyId"] != state["partyId"]
        or c["status"] != "active"
        or c["archivedAt"] is not None
        or c["createdAt"] != now
        or c["updatedAt"] != now
        for c, request in zip(contacts, payload["contacts"], strict=True)
    ):
        raise ValueError("Initial contacts differ.")
    return expected


def _apply_profile_patch(command, payload, previous, expected):
    if (
        not set(payload)
        <= {"notes", "do_not_contact", "preferred_contact_method_id", "official_ids"}
        or not payload
    ):
        raise ValueError("Profile command fields differ.")
    TenantProfilePatchCommand(**payload)
    if previous["archivedAt"] is not None:
        raise ValueError("Archived Tenant was edited.")
    names = {
        "notes": "notes",
        "do_not_contact": "doNotContact",
        "preferred_contact_method_id": "preferredContactMethodId",
        "official_ids": "officialIds",
    }
    expected.update({names[k]: v for k, v in payload.items()})
    if "official_ids" in payload:
        expected["officialIds"] = [item.to_dict() for item in official_ids(payload["official_ids"])]
    if command.action == "resolve_contact" and set(payload) != {"preferred_contact_method_id"}:
        raise ValueError("Resolution fields differ.")


def _changed_profile(previous, command, payload, now):
    if previous is None:
        raise ValueError("Missing initial receipt.")
    expected = dict(previous)
    if command.action in {"patch", "resolve_contact"}:
        _apply_profile_patch(command, payload, previous, expected)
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


def _validate_tenant_result(result, state):
    if (
        set(result)
        != {
            "id",
            "partyKind",
            "displayName",
            "createdAt",
            "updatedAt",
            "archivedAt",
            "revision",
            "partyRevision",
            "profile",
            "contactMethods",
            "operationId",
        }
        or result["id"] != state["partyId"]
        or type(result["partyRevision"]) is not int
        or result["partyRevision"] < 1
    ):
        raise ValueError("Tenant result fields differ.")
    for field in ("createdAt", "updatedAt"):
        _utc(result[field])
    if result["archivedAt"] is not None:
        _utc(result["archivedAt"])
    for contact in result["contactMethods"]:
        _uuid(contact["id"])
        _uuid(contact["partyId"])
