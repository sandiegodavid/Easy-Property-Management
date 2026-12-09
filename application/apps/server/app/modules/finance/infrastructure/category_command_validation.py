"""Reconstruct expense category receipts from original requests and audit evidence."""

from __future__ import annotations

from dataclasses import asdict, replace

from sqlalchemy import text

from app.modules.finance.application.category_command_specs import (
    EXPENSE_CATEGORY_COMMAND_SPECS,
    EXPENSE_CATEGORY_RECEIPT_ADAPTER,
)
from app.modules.finance.application.category_commands import ExpenseCategoryCommand
from app.modules.finance.domain.category_seeds import (
    EXPENSE_CATEGORY_SEEDS,
    EXPENSE_CATEGORY_SEED_TIMESTAMP,
)
from app.modules.finance.domain.expense_models import (
    CategoryCreateCommand,
    CategoryPatchCommand,
    ExpenseCategory,
    category_normalized_name,
)
from app.modules.finance.domain.models import FinanceError, VoidCommand
from app.modules.finance.infrastructure.sqlalchemy_models import (
    CATEGORY_COMMAND_TRIGGERS,
    ExpenseCategoryCommandOperationModel,
    ExpenseCategoryModel,
)
from app.platform.command_history import (
    ChainValidatorConfig,
    ProofContext,
    ValidationInputs,
    canonical_json,
    canonical_utc as _utc,
    canonical_uuid,
    validate_command_chain,
)
from app.platform.migration_errors import MigrationSchemaError


class _ExpenseCategoryReceiptStorage:
    def load_ordered_receipts(self, connection):
        return connection.execute(
            ExpenseCategoryCommandOperationModel.__table__.select().order_by(text("rowid"))
        ).mappings()


def validate_category_triggers(connection):
    actual = dict(
        connection.execute(
            text(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' "
                "AND name NOT LIKE 'epm_closed_%' "
                "AND tbl_name = 'expense_category_command_operations'"
            )
        ).all()
    )

    def normalize(value):
        return " ".join(value.strip().split()).lower()

    if {key: normalize(value) for key, value in actual.items()} != {
        key: normalize(value) for key, value in CATEGORY_COMMAND_TRIGGERS.items()
    }:
        raise MigrationSchemaError("Expense category receipt triggers are incompatible.")


def validate_category_commands(connection):
    validate_category_triggers(connection)
    try:
        _history(connection)
    except (FinanceError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError("Expense category command history is invalid.") from error


def _same(actual, expected):
    if canonical_json(actual) != canonical_json(expected):
        raise ValueError("Expense category evidence differs from original command.")


def _strip_lifecycle_reason(snapshot: dict[str, object]) -> dict[str, object]:
    snapshot.pop("lifecycleReason", None)
    return snapshot


def _state(state):
    if not isinstance(state, dict):
        raise ValueError("Category state must be an object.")
    canonical_uuid(state["id"])
    command = CategoryCreateCommand(
        state["displayName"], state["description"], state["displayOrder"]
    )
    _same(
        asdict(command),
        {
            "display_name": state["displayName"],
            "description": state["description"],
            "display_order": state["displayOrder"],
        },
    )
    if (
        state["normalizedName"] != category_normalized_name(command.display_name)
        or type(state["revision"]) is not int
        or state["revision"] < 1
        or _utc(state["updatedAt"]) < _utc(state["createdAt"])
    ):
        raise ValueError("Category state is invalid.")
    if state["archivedAt"] is not None and (
        _utc(state["archivedAt"]) < _utc(state["createdAt"])
        or _utc(state["archivedAt"]) > _utc(state["updatedAt"])
    ):
        raise ValueError("Category lifecycle timestamps are invalid.")


def _transition(command, previous, category_id, stamp):
    payload = command.payload
    if command.action == "create":
        if previous is not None:
            raise ValueError("Category was already created.")
        normalized = CategoryCreateCommand(**payload)
        _same(payload, asdict(normalized))
        return ExpenseCategory(
            id=category_id,
            display_name=normalized.display_name,
            normalized_name=category_normalized_name(normalized.display_name),
            description=normalized.description,
            display_order=normalized.display_order,
            archived_at=None,
            created_at=stamp,
            updated_at=stamp,
            revision=1,
        ).to_dict()
    if previous is None or _utc(stamp) < _utc(previous["updatedAt"]):
        raise ValueError("Category command lacks its predecessor.")
    state = dict(previous)
    if command.action == "patch":
        normalized = CategoryPatchCommand(fields=frozenset(payload), **payload)
        _same(payload, {field: getattr(normalized, field) for field in normalized.fields})
        names = {
            "display_name": "displayName",
            "description": "description",
            "display_order": "displayOrder",
        }
        state.update({names[field]: value for field, value in payload.items()})
        state["normalizedName"] = category_normalized_name(state["displayName"])
    else:
        normalized = VoidCommand(**payload)
        _same(payload, asdict(normalized))
        if (previous["archivedAt"] is not None) == (command.action == "archive"):
            raise ValueError("Duplicate category lifecycle command.")
        state["archivedAt"] = stamp if command.action == "archive" else None
    if state != previous:
        state.update(updatedAt=stamp, revision=previous["revision"] + 1)
    return state


def _validate_request(row, request, _result) -> None:
    if set(request) != {"action", "categoryId", "expectedRevision", "payload"} or not isinstance(
        request["payload"], dict
    ):
        raise ValueError("Category request or result is not canonical.")
    command = ExpenseCategoryCommand(
        request["action"],
        request["categoryId"],
        request["expectedRevision"],
        row["idempotency_key"],
        request["payload"],
    )
    if command.action != row["action"] or command.category_id != (
        None if command.action == "create" else row["category_id"]
    ):
        raise ValueError("Category revision lineage differs.")


def _history(connection):
    current = {
        row["id"]: ExpenseCategory(**row).to_dict()
        for row in connection.execute(ExpenseCategoryModel.__table__.select()).mappings()
    }
    seeds = {
        seed[0]: ExpenseCategory(
            id=seed[0],
            display_name=seed[1],
            normalized_name=seed[2],
            description=None,
            display_order=order,
            archived_at=None,
            created_at=EXPENSE_CATEGORY_SEED_TIMESTAMP,
            updated_at=EXPENSE_CATEGORY_SEED_TIMESTAMP,
            revision=1,
        ).to_dict()
        for order, seed in enumerate(EXPENSE_CATEGORY_SEEDS)
    }
    tips = dict(seeds)
    order_state = {"last_position": 0}

    def prove(ctx: ProofContext) -> None:
        row, request, result = ctx.row, ctx.request, ctx.response
        command = ExpenseCategoryCommand(
            request["action"],
            request["categoryId"],
            request["expectedRevision"],
            row["idempotency_key"],
            request["payload"],
        )
        state = _transition(command, ctx.previous, row["category_id"], row["created_at"])
        _state(state)
        _same(result, {**state, "operationId": row["id"]})
        if state["revision"] != row["resulting_revision"]:
            raise ValueError("Category result revision differs.")
        if state["archivedAt"] is None and any(
            item["id"] != state["id"]
            and item["archivedAt"] is None
            and item["normalizedName"] == state["normalizedName"]
            for item in tips.values()
        ):
            raise ValueError("Category command duplicates an active name.")
        op_pos = int(ctx.operation_event["_audit_position"])
        _utc(ctx.operation_event["occurred_at"])
        if ctx.operation_event["schema_version"] != 1:
            raise ValueError("Category audit identity differs.")
        if ctx.effective:
            ev = ctx.correlated_events[0]
            ev_pos = int(ev["_audit_position"])
            _utc(ev["occurred_at"])
            if (
                ev["schema_version"] != 1
                or ev_pos <= order_state["last_position"]
                or ev_pos >= op_pos
            ):
                raise ValueError("Category correlated audit count or order differs.")
            expected_after = dict(state)
            if command.action in {"archive", "restore"}:
                expected_after["lifecycleReason"] = command.payload["reason"]
            _same(ctx.raw_after, expected_after)
        elif op_pos <= order_state["last_position"]:
            raise ValueError("Category correlated audit count or order differs.")
        order_state["last_position"] = op_pos
        tips[state["id"]] = state

    specs = {
        action: replace(spec, proof=prove)
        for action, spec in EXPENSE_CATEGORY_COMMAND_SPECS.items()
    }
    config = ChainValidatorConfig(
        specs=specs,
        adapter=EXPENSE_CATEGORY_RECEIPT_ADAPTER,
        snapshot_normalizer=_strip_lifecycle_reason,
        request_validator=_validate_request,
    )
    validate_command_chain(
        connection,
        config=config,
        storage=_ExpenseCategoryReceiptStorage(),
        inputs=ValidationInputs(initial_states=seeds, current_states=current),
    )
