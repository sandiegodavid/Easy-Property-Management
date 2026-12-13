"""Exact current schema and retained inventory command history."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from sqlalchemy import CheckConstraint, inspect

from app.modules.portfolio.api.router import (
    PropertyMutationResponse,
    SpaceInventoryMutationResponse,
)
from app.modules.portfolio.application.inventory_command_specs import (
    INVENTORY_COMMAND_SPECS,
    INVENTORY_RECEIPT_ADAPTER,
)
from app.modules.portfolio.application.inventory_commands import inventory_state
from app.modules.portfolio.domain.models import (
    Property,
    PropertyOwnership,
    Space,
    validate_ownership_shares,
)
from app.modules.portfolio.infrastructure.inventory_triggers import INVENTORY_TRIGGERS
from app.modules.portfolio.infrastructure.sqlalchemy_models import PortfolioInventoryOperationModel
from app.platform.command_history import (
    ChainValidatorConfig,
    ProofContext,
    ValidationInputs,
    validate_command_chain,
)
from app.platform.command_history import (
    canonical_utc as _utc,
)
from app.platform.migration_errors import MigrationSchemaError


class _InventoryReceiptStorage:
    def load_ordered_receipts(self, connection):
        return connection.exec_driver_sql(
            "SELECT * FROM portfolio_inventory_operations "
            "ORDER BY property_id, result_revision, effective DESC, created_at, id"
        ).mappings()


def _normalise(sql):
    return "".join(sql.lower().split())


def validate_inventory_commands(connection):
    try:
        _schema(connection)
        _history(connection)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError(
            f"Portfolio inventory command schema or history is invalid: {error}"
        ) from error


def _schema(connection):
    table = PortfolioInventoryOperationModel.__table__
    inspector = inspect(connection)
    if not inspector.has_table(table.name):
        raise ValueError("Inventory receipts are missing.")
    columns = inspector.get_columns(table.name)
    if {item["name"] for item in columns} != set(table.columns.keys()):
        raise ValueError("Inventory receipt columns differ.")
    for item in columns:
        expected = table.columns[item["name"]]
        if (
            bool(item["nullable"]) != expected.nullable
            or bool(item["primary_key"]) != expected.primary_key
            or str(item["type"]).upper() != str(expected.type).upper()
        ):
            raise ValueError("Inventory column definition differs.")
    if {tuple(item["column_names"]) for item in inspector.get_unique_constraints(table.name)} != {
        ("idempotency_key",)
    }:
        raise ValueError("Inventory keys must be globally unique.")
    keys = {
        (
            tuple(item["constrained_columns"]),
            item["referred_table"],
            tuple(item["referred_columns"]),
        )
        for item in inspector.get_foreign_keys(table.name)
    }
    if keys != {(("property_id",), "properties", ("id",))}:
        raise ValueError("Inventory receipt references differ.")
    checks = {
        _normalise(str(item.sqltext))
        for item in table.constraints
        if isinstance(item, CheckConstraint)
    }
    if {
        _normalise(item["sqltext"]) for item in inspector.get_check_constraints(table.name)
    } != checks:
        raise ValueError("Inventory receipt checks differ.")
    indexes = inspector.get_indexes(table.name)
    if len(indexes) != 1 or (
        indexes[0]["name"],
        tuple(indexes[0]["column_names"]),
        bool(indexes[0]["unique"]),
        _normalise(str(indexes[0].get("dialect_options", {}).get("sqlite_where", ""))),
    ) != ("inventory_property_revision", ("property_id", "result_revision"), True, "effective=1"):
        raise ValueError("Inventory revision index differs.")
    triggers = dict(
        connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
            "AND name NOT LIKE 'epm_closed_%' AND tbl_name='portfolio_inventory_operations'"
        ).all()
    )
    if {key: _normalise(value) for key, value in triggers.items()} != {
        key: _normalise(value) for key, value in INVENTORY_TRIGGERS.items()
    }:
        raise ValueError("Inventory immutability triggers differ.")


def _is_owned_inventory_event(event: Mapping[str, object]) -> bool:
    if event["entity_type"] == "portfolio_inventory_operation":
        return True
    return event["entity_type"] == "property" and event["action"] == "inventory_command_applied"


def _validate_inventory_request(spaces: dict[str, list[Space]]):
    def _validate(row, request, response) -> None:
        action, property_id = row["action"], row["property_id"]
        if (
            set(request) != {"action", "targetId", "expectedPropertyRevision", "payload"}
            or request["action"] != action
            or type(request["expectedPropertyRevision"]) is not int
            or request["expectedPropertyRevision"] != row["expected_revision"]
            or not isinstance(request["payload"], dict)
        ):
            raise ValueError("Inventory request identity differs.")
        target = _inventory_target(request, action, spaces, property_id)
        if (
            response.get("operationId") != row["id"]
            or type(response.get("propertyRevision")) is not int
            or response["propertyRevision"] != row["result_revision"]
            or response.get("asOf") != row["created_at"]
        ):
            raise ValueError("Inventory response identity differs.")
        if "propertyId" in response:
            SpaceInventoryMutationResponse.model_validate(response)
            if response["propertyId"] != property_id or (
                action != "add_space" and response["id"] != target
            ):
                raise ValueError("Space result target differs.")
        else:
            PropertyMutationResponse.model_validate(response)
            if response["id"] != property_id:
                raise ValueError("Property result target differs.")
        committed = _utc(row["created_at"], strict_isoformat=False)
        if _utc(response["updatedAt"], strict_isoformat=False) > committed:
            raise ValueError("Inventory result timestamp follows commit.")

    return _validate


def _prove_inventory(ctx: ProofContext) -> None:
    row, response, after = ctx.row, ctx.response, ctx.after
    property_id = row["property_id"]
    assert after is not None
    if after["property"]["propertyRevision"] != row["result_revision"]:
        raise ValueError("Inventory effect chain differs.")
    if ctx.effective and after["property"]["updatedAt"] != row["created_at"]:
        raise ValueError("Inventory effect chain differs.")
    for space in after["spaces"]:
        if space["propertyId"] != property_id:
            raise ValueError("Inventory witness has a foreign space.")
    if "propertyId" in response:
        expected_space = next(item for item in after["spaces"] if item["id"] == response["id"])
        if any(
            response.get(key) != value
            for key, value in expected_space.items()
            if key not in {"normalizedName", "archivedByPropertyOperationId"}
        ):
            raise ValueError("Space response and inventory effect differ.")
    elif any(response.get(key) != value for key, value in after["property"].items()):
        raise ValueError("Property response and inventory effect differ.")


def _history(connection):
    properties = {
        row["id"]: Property(**dict(row))
        for row in connection.exec_driver_sql("SELECT * FROM properties").mappings()
    }
    spaces: dict[str, list[Space]] = {}
    ownerships: dict[str, list[PropertyOwnership]] = {}
    for row in connection.exec_driver_sql("SELECT * FROM spaces").mappings():
        item = Space(**dict(row))
        spaces.setdefault(item.property_id, []).append(item)
    for row in connection.exec_driver_sql("SELECT * FROM property_ownerships").mappings():
        item = PropertyOwnership(**dict(row))
        if item.share_basis_points is not None and (
            type(item.share_basis_points) is not int or not 1 <= item.share_basis_points <= 10000
        ):
            raise ValueError("Invalid retained ownership share.")
        ownerships.setdefault(item.property_id, []).append(item)
    for items in ownerships.values():
        for day in {
            value for item in items for value in (item.starts_on, item.ends_on) if value is not None
        }:
            validate_ownership_shares(
                [
                    item.share_basis_points
                    for item in items
                    if item.starts_on <= day and (item.ends_on is None or day < item.ends_on)
                ]
            )
    current_states = {
        property_id: inventory_state(
            (prop, ownerships.get(property_id, []), {}, spaces.get(property_id, []))
        )
        for property_id, prop in properties.items()
    }
    specs = {
        action: replace(spec, proof=_prove_inventory)
        for action, spec in INVENTORY_COMMAND_SPECS.items()
    }
    config = ChainValidatorConfig(
        specs=specs,
        adapter=INVENTORY_RECEIPT_ADAPTER,
        request_validator=_validate_inventory_request(spaces),
        owned_event_predicate=_is_owned_inventory_event,
    )
    validate_command_chain(
        connection,
        config=config,
        storage=_InventoryReceiptStorage(),
        inputs=ValidationInputs(current_states=current_states),
    )


def _inventory_target(request, action, spaces, property_id):
    target = request["targetId"]
    if action == "create_property":
        if target is not None:
            raise ValueError("Creation target must be unassigned.")
    elif action in {"patch_space", "archive_space", "restore_space"}:
        if target not in {item.id for item in spaces.get(property_id, [])}:
            raise ValueError("Space target belongs to another property.")
    elif target != property_id:
        raise ValueError("Property target differs.")
    return target
