"""Category and assignment receipts reconstructed against immutable audit history."""

import json
from dataclasses import asdict, replace

from sqlalchemy import text

from app.modules.vendors.application.category_command_specs import (
    CATEGORY_COMMAND_SPECS,
    CATEGORY_RECEIPT_ADAPTER,
)
from app.modules.vendors.application.category_commands import CategoryCommand
from app.platform.command_history import (
    ChainValidatorConfig,
    ListReceiptStorage,
    ProofContext,
    ValidationInputs,
    canonical_uuid as _uuid,
    validate_command_chain,
)
from app.modules.vendors.application.service import (
    ProviderCategoryCommand,
    ProviderCategoryPatchCommand,
    UNSET,
)
from app.modules.vendors.domain.category_normalization import normalize_provider_category_name
from app.modules.vendors.domain.category_seeds import PROVIDER_CATEGORY_SEEDS
from app.modules.vendors.domain.models import ProviderCategory, ProviderCategoryAssignment
from app.modules.vendors.infrastructure.sqlalchemy_models import (
    ProviderCategoryModel,
    ProviderCategoryCommandOperationModel,
    ProviderCategoryAssignmentModel,
)


class CategoryHistory:
    def __init__(self, connection, audits):
        self.connection = connection
        self.audits = audits
        self._audit_index = {event["id"]: idx for idx, event in enumerate(audits)}
        self.current = {
            r["id"]: ProviderCategory(**r)
            for r in connection.execute(ProviderCategoryModel.__table__.select()).mappings()
        }
        self.operations = (
            connection.execute(
                ProviderCategoryCommandOperationModel.__table__.select().order_by(text("rowid"))
            )
            .mappings()
            .all()
        )
        self.origins = {}
        for seed in PROVIDER_CATEGORY_SEEDS:
            row = self.current[seed.id]
            self.origins[seed.id] = {
                "id": seed.id,
                "displayName": seed.display_name,
                "normalizedName": seed.normalized_name,
                "description": None,
                "displayOrder": seed.display_order,
                "createdAt": row.created_at,
                "updatedAt": row.created_at,
                "archivedAt": None,
                "archiveReason": None,
                "revision": 1,
            }

    def _validate_request(self, row, request, result) -> None:
        if set(request) != {"action", "categoryId", "expectedRevision", "payload"}:
            raise ValueError("Category receipt request differs.")
        command = CategoryCommand(
            request["action"],
            request["categoryId"],
            request["expectedRevision"],
            row["idempotency_key"],
            request["payload"],
        )
        if (
            command.action != row["action"]
            or command.expected_revision != row["expected_revision"]
            or command.category_id != (None if command.action == "create" else row["category_id"])
        ):
            raise ValueError("Category receipt lineage differs.")
        if (
            set(result) != {"category", "revision", "operationId"}
            or result["operationId"] != row["id"]
            or type(result["revision"]) is not int
            or result["revision"] != row["resulting_revision"]
        ):
            raise ValueError("Category receipt result differs.")

    def _prove(self, ctx: ProofContext) -> None:
        row, request, result = ctx.row, ctx.request, ctx.response
        command = CategoryCommand(
            request["action"],
            request["categoryId"],
            request["expectedRevision"],
            row["idempotency_key"],
            request["payload"],
        )
        state = dict(result["category"])
        count = state.pop("effectiveProviderCount")
        expected = category_transition(command, ctx.previous, row["category_id"], row["created_at"])
        if state != expected or state["revision"] != result["revision"]:
            raise ValueError("Category command transition differs.")
        position = self._audit_index[ctx.operation_event["id"]]
        if type(count) is not int or count != self.count_at(state, position):
            raise ValueError("Category original effective count differs.")
        if ctx.effective:
            if ctx.after != state:
                raise ValueError("Category transition audit differs.")
            if int(ctx.correlated_events[0]["_audit_position"]) >= int(
                ctx.operation_event["_audit_position"]
            ):
                raise ValueError("Category transition audit differs.")
        elif ctx.previous != state:
            raise ValueError("Category no-op altered state.")
        if (
            command.action == "create"
            and self.current[state["id"]].create_idempotency_key != row["idempotency_key"]
        ):
            raise ValueError("Category creation key differs.")

    def validate(self):
        specs = {
            action: replace(spec, proof=self._prove)
            for action, spec in CATEGORY_COMMAND_SPECS.items()
        }
        config = ChainValidatorConfig(
            specs=specs,
            adapter=CATEGORY_RECEIPT_ADAPTER,
            request_validator=self._validate_request,
        )
        validate_command_chain(
            self.connection,
            config=config,
            storage=ListReceiptStorage(self.operations),
            inputs=ValidationInputs(
                initial_states=self.origins,
                current_states={key: item.to_dict() for key, item in self.current.items()},
            ),
        )

    def at(self, category_id, correlation):
        receipt = next(
            a
            for a in self.audits
            if a["entity_type"] == "provider_command_operation"
            and a["correlation_id"] == correlation
        )
        state = self.origins.get(category_id)
        for event in self.audits[: self.audits.index(receipt)]:
            if event["entity_type"] == "provider_category" and event["entity_id"] == category_id:
                state = json.loads(event["after_snapshot"])
        if state is None:
            raise ValueError("Assignment lacks category history.")
        return state

    def count_at(self, category, position):
        if category["archivedAt"] is not None:
            return 0
        profiles, assignments = {}, {}
        for event in self.audits[:position]:
            if event["entity_type"] == "provider_profile":
                profiles[event["entity_id"]] = json.loads(event["after_snapshot"])
            elif event["entity_type"] == "provider_category_assignment":
                assignments[event["entity_id"]] = json.loads(event["after_snapshot"])
        return sum(
            item["categoryId"] == category["id"]
            and item["archivedAt"] is None
            and profiles[item["providerPartyId"]]["archivedAt"] is None
            for item in assignments.values()
        )


def category_transition(command, previous, category_id, now):
    if command.action == "create":
        return _category_create_state(command, category_id, now)
    expected = dict(previous)
    if command.action == "patch":
        _apply_category_patch(expected, previous, command.payload)
    elif command.action == "archive":
        _apply_category_archive(expected, previous, command.payload, now)
    else:
        if command.payload != {"confirmed": True}:
            raise ValueError("Invalid category restore command.")
        expected.update(archivedAt=None, archiveReason=None)
    if expected != previous:
        expected.update(updatedAt=now, revision=previous["revision"] + 1)
    return expected


def _category_create_state(command, category_id, now):
    fields = command.payload
    normalized = ProviderCategoryCommand(idempotency_key=command.idempotency_key, **fields)
    if {k: v for k, v in asdict(normalized).items() if k != "idempotency_key"} != fields:
        raise ValueError("Category creation is not normalized.")
    return {
        "id": category_id,
        "displayName": normalized.display_name,
        "normalizedName": normalize_provider_category_name(normalized.display_name),
        "description": normalized.description,
        "displayOrder": normalized.display_order,
        "createdAt": now,
        "updatedAt": now,
        "archivedAt": None,
        "archiveReason": None,
        "revision": 1,
    }


def _apply_category_patch(expected, previous, fields):
    if previous["archivedAt"] is not None:
        raise ValueError("Archived category patch.")
    normalized = ProviderCategoryPatchCommand(**fields)
    if {k: v for k, v in normalized.__dict__.items() if v is not UNSET} != fields:
        raise ValueError("Category patch is not normalized.")
    names = {
        "display_name": "displayName",
        "description": "description",
        "display_order": "displayOrder",
    }
    expected.update({names[k]: v for k, v in fields.items()})
    expected["normalizedName"] = normalize_provider_category_name(expected["displayName"])


def _apply_category_archive(expected, previous, fields, now):
    reason = fields.get("reason")
    if (
        set(fields) != {"confirmed", "reason"}
        or fields["confirmed"] is not True
        or not isinstance(reason, str)
        or not 1 <= len(reason) <= 1000
        or reason.strip() != reason
    ):
        raise ValueError("Invalid category archive command.")
    if previous["archivedAt"] is not None:
        if reason != previous["archiveReason"]:
            raise ValueError("Changed archive retry.")
    else:
        expected.update(archivedAt=now, archiveReason=reason)


class AssignmentHistory:
    def __init__(self, connection, audits, categories):
        self.audits, self.categories = audits, categories
        self.tips, self.seen = {}, set()
        self.current = {
            r["id"]: ProviderCategoryAssignment(**r).to_dict()
            for r in connection.execute(
                ProviderCategoryAssignmentModel.__table__.select()
            ).mappings()
        }
        self.creation_keys = {
            r["id"]: r["create_idempotency_key"]
            for r in connection.execute(
                ProviderCategoryAssignmentModel.__table__.select()
            ).mappings()
        }

    def initial(self, operation):
        for event in self.audits:
            if (
                event["entity_type"] == "provider_category_assignment"
                and event["correlation_id"] == operation["correlation_id"]
            ):
                if event["action"] != "created" or event["entity_id"] in self.tips:
                    raise ValueError("Invalid initial assignment.")
                state = json.loads(event["after_snapshot"])
                category = self.categories.at(state["categoryId"], operation["correlation_id"])
                if category["archivedAt"] is not None:
                    raise ValueError("Initial assignment used an archived category.")
                self.tips[event["entity_id"]] = state
                self.seen.add(event["id"])

    def validate(self, command, row, result, profile):
        verb, payload, state = (
            command.action.removeprefix("assignment_"),
            command.payload,
            result["item"],
        )
        self._validate_assignment_envelope(verb, payload, (row, result, profile))
        previous = self.tips.get(state["id"])
        expected = self._expected_assignment_state(verb, payload, (row, state, previous))
        if expected != state:
            raise ValueError("Assignment result differs from command.")
        self._validate_assignment_audit(verb, row, state, previous)
        self.tips[state["id"]] = state
        return state != previous

    def _validate_assignment_envelope(self, verb, payload, context):
        row, result, profile = context
        state = result["item"]
        if result["kind"] != "assignment" or profile["archivedAt"] is not None:
            raise ValueError("Invalid assignment result/lifecycle.")
        _uuid(state["id"])
        expected_keys = {"assignment_id"} | (
            {"category_id", "expected_category_revision"}
            if verb == "create"
            else {"confirmed", "reason"}
            if verb == "archive"
            else {"confirmed", "expected_category_revision"}
        )
        if (
            set(payload) != expected_keys
            or state["providerPartyId"] != row["party_id"]
            or payload["assignment_id"] != (None if verb == "create" else state["id"])
        ):
            raise ValueError("Assignment request differs.")
        category = self.categories.at(state["categoryId"], row["correlation_id"])
        if result["category"] != category:
            raise ValueError("Assignment category snapshot differs.")
        if verb != "archive" and (
            type(payload["expected_category_revision"]) is not int
            or payload["expected_category_revision"] != category["revision"]
            or category["archivedAt"] is not None
        ):
            raise ValueError("Assignment category revision/lifecycle differs.")

    def _expected_assignment_state(self, verb, payload, context):
        row, state, previous = context
        if verb == "create":
            if (
                previous
                or state["categoryId"] != payload["category_id"]
                or self.creation_keys[state["id"]] != row["idempotency_key"]
            ):
                raise ValueError("Assignment identity differs.")
            return {
                "id": state["id"],
                "providerPartyId": row["party_id"],
                "categoryId": payload["category_id"],
                "createdAt": row["created_at"],
                "updatedAt": row["created_at"],
                "archivedAt": None,
                "archiveReason": None,
            }
        if previous is None or payload["confirmed"] is not True:
            raise ValueError("Assignment lifecycle command differs.")
        expected = dict(previous)
        if verb == "archive":
            reason = payload["reason"]
            if (
                not isinstance(reason, str)
                or not 1 <= len(reason) <= 1000
                or reason.strip() != reason
                or (previous["archivedAt"] is not None and reason != previous["archiveReason"])
            ):
                raise ValueError("Assignment archive reason differs.")
            if previous["archivedAt"] is None:
                expected.update(
                    archivedAt=row["created_at"],
                    archiveReason=reason,
                    updatedAt=row["created_at"],
                )
        elif previous["archivedAt"] is not None:
            expected.update(archivedAt=None, archiveReason=None, updatedAt=row["created_at"])
        return expected

    def _validate_assignment_audit(self, verb, row, state, previous):
        events = [
            a
            for a in self.audits
            if a["entity_type"] == "provider_category_assignment"
            and a["entity_id"] == state["id"]
            and a["correlation_id"] == row["correlation_id"]
        ]
        if state != previous:
            action = {"create": "created", "archive": "archived", "restore": "restored"}[verb]
            if (
                len(events) != 1
                or events[0]["action"] != action
                or json.loads(events[0]["after_snapshot"]) != state
                or (
                    json.loads(events[0]["before_snapshot"])
                    if events[0]["before_snapshot"]
                    else None
                )
                != previous
            ):
                raise ValueError("Assignment audit differs.")
            self.seen.add(events[0]["id"])
        elif events:
            raise ValueError("Assignment no-op audit differs.")

    def finish(self):
        if self.current != self.tips or any(
            a["entity_type"] == "provider_category_assignment" and a["id"] not in self.seen
            for a in self.audits
        ):
            raise ValueError("Retained assignment differs from its receipts.")
