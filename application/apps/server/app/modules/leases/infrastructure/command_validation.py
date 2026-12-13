"""Exact schema and retained command history for current-format Leasing."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from json import loads

from sqlalchemy import inspect

from app.modules.leases.api.router import (
    LeaseMutationResponse,
    TerminationCaseMutationResponse,
    TimelineLeaseResponse,
)
from app.modules.leases.application.command_specs import (
    LEASE_COMMAND_SPECS,
    LEASE_RECEIPT_ADAPTER,
)
from app.modules.leases.application.commands import TIMELINE_ACTIONS
from app.modules.leases.domain.models import (
    Lease,
    LeaseParticipant,
    LeaseRenewalOption,
    LeaseTerm,
    LeaseTermRecurringCharge,
)
from app.modules.leases.infrastructure.command_triggers import LEASE_COMMAND_TRIGGERS
from app.modules.leases.infrastructure.schema_validation import _normalise
from app.modules.leases.infrastructure.sqlalchemy_models import LeaseCommandOperationModel
from app.modules.portfolio.application.source_timeline import SourceTimelineOperationReader
from app.platform.command_history import (
    ChainValidatorConfig,
    ProofContext,
    ValidationInputs,
    validate_command_chain,
)
from app.platform.command_history import (
    canonical_utc as _utc,
)
from app.platform.command_history import (
    canonical_uuid as _uuid,
)
from app.platform.migration_errors import MigrationSchemaError


class _LeaseReceiptStorage:
    def load_ordered_receipts(self, connection):
        return connection.exec_driver_sql(
            "SELECT * FROM lease_command_operations "
            "ORDER BY lease_id, result_revision, effective DESC, created_at, id"
        ).mappings()


def validate_lease_commands(connection, source_operations: SourceTimelineOperationReader) -> None:
    try:
        _schema(connection)
        _history(connection, source_operations)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError(
            f"LEASE-001 command schema or retained history is invalid: {error}"
        ) from error


def _schema(connection):
    table, inspector = _validate_columns(connection)
    uniques = {tuple(item["column_names"]) for item in inspector.get_unique_constraints(table.name)}
    if uniques != {("idempotency_key",)}:
        raise ValueError("Lease command keys must be unique.")
    indexes = {
        (item["name"], tuple(item["column_names"]), bool(item["unique"]))
        for item in inspector.get_indexes(table.name)
    }
    if indexes != {("lease_commands_lease_revision", ("lease_id", "result_revision"), True)}:
        raise ValueError("Lease revision index differs.")
    index = inspector.get_indexes(table.name)[0]
    if (
        str(index.get("dialect_options", {}).get("sqlite_where", "")).replace(" ", "")
        != "effective=1"
    ):
        raise ValueError("Lease revision index must exclude no-ops.")
    foreign_keys = {
        (
            tuple(item["constrained_columns"]),
            item["referred_table"],
            tuple(item["referred_columns"]),
        )
        for item in inspector.get_foreign_keys(table.name)
    }
    if foreign_keys != {(("lease_id",), "leases", ("id",))}:
        raise ValueError("Lease command references differ.")
    checks = {_normalise(item["sqltext"]) for item in inspector.get_check_constraints(table.name)}
    expected_checks = {
        _normalise(str(item.sqltext)) for item in table.constraints if hasattr(item, "sqltext")
    }
    if checks != expected_checks:
        raise ValueError("Lease command checks differ.")
    triggers = dict(
        connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
            "AND name NOT LIKE 'epm_closed_%' AND tbl_name='lease_command_operations'"
        ).all()
    )
    if {key: _normalise(value) for key, value in triggers.items()} != {
        key: _normalise(value) for key, value in LEASE_COMMAND_TRIGGERS.items()
    }:
        raise ValueError("Lease receipt immutability differs.")


def _is_owned_lease_event(event: Mapping[str, object]) -> bool:
    if event["entity_type"] == "lease_command_operation":
        return True
    return event["entity_type"] == "lease" and event["action"] == "command_applied"


def _validate_lease_request(leases: dict[str, dict], cases: dict[str, str]):
    def _validate(row, request, response) -> None:
        action = row["action"]
        if (
            set(request) != {"action", "targetKind", "targetId", "expectedLeaseRevision", "payload"}
            or request["action"] != action
            or request["expectedLeaseRevision"] != row["expected_revision"]
            or type(request["expectedLeaseRevision"]) is not int
            or not isinstance(request["payload"], dict)
        ):
            raise ValueError("Command identity differs from its request.")
        lease = leases[row["lease_id"]]
        target = request["targetId"]
        _uuid(target)
        if request["targetKind"] == "space":
            valid_target = action == "create" and target == lease["space_id"]
        elif request["targetKind"] == "lease":
            valid_target = target == lease["id"] and action != "create"
        elif request["targetKind"] == "termination_case":
            valid_target = cases.get(target) == lease["id"]
        else:
            valid_target = False
        if not valid_target:
            raise ValueError("Command target is invalid.")
        if (
            response.get("leaseRevision") != row["result_revision"]
            or type(response.get("leaseRevision")) is not int
            or response.get("operationId") != row["id"]
        ):
            raise ValueError("Response identity differs.")

    return _validate


def _prove_lease_timeline(
    connection,
    source_operations: SourceTimelineOperationReader,
    ctx: ProofContext,
    lease: dict,
    cases: dict[str, str],
) -> None:
    row, request, response, prior = ctx.row, ctx.request, ctx.response, ctx.previous
    action = row["action"]
    draft_void = action == "void" and prior is not None and prior.get("status") == "draft"
    start_date_timeline = (
        action == "correct_start_date"
        and ctx.effective
        and prior is not None
        and response.get("occupancyStartsOn") != prior.get("occupancyStartsOn")
    )
    if (action in TIMELINE_ACTIONS and not draft_void) or start_date_timeline:
        TimelineLeaseResponse.model_validate(response)
        source = source_operations.source_timeline_operation(connection, row["idempotency_key"])
        if source is None:
            raise ValueError("Portfolio source receipt is missing.")
        recorded = loads(source["result_snapshot"])
        if (
            source["id"] != row["id"]
            or source["space_id"] != lease["space_id"]
            or source["created_at"] != row["created_at"]
            or recorded.get("consumerResult") != response
            or recorded.get("sourceKind") != "lease"
            or recorded.get("sourceId") != lease["id"]
            or recorded.get("action")
            != ("terminated" if action == "complete_termination_case" else action)
            or recorded.get("correlationId") != row["correlation_id"]
            or source["result_revision"] != response["revision"]
            or response["revision"] != request["payload"]["expectedSpaceRevision"] + 1
        ):
            raise ValueError("Lease and Portfolio receipts disagree.")
    elif action == "correct_start_date":
        TimelineLeaseResponse.model_validate(response)
        if (
            source_operations.source_timeline_operation(connection, row["idempotency_key"])
            is not None
        ):
            raise ValueError("Unexpected Portfolio source receipt for start-date correction.")
    elif response.get("leaseId") is not None:
        TerminationCaseMutationResponse.model_validate(response)
        if cases.get(response["id"]) != lease["id"] or response["leaseId"] != lease["id"]:
            raise ValueError("Termination result belongs to another lease.")
    else:
        LeaseMutationResponse.model_validate(response)


def _history(connection, source_operations: SourceTimelineOperationReader):
    leases = {
        row["id"]: dict(row)
        for row in connection.exec_driver_sql("SELECT * FROM leases").mappings()
    }
    cases = dict(
        connection.exec_driver_sql("SELECT id, lease_id FROM lease_termination_cases").all()
    )
    current_states = {lease_id: Lease(**lease).to_dict() for lease_id, lease in leases.items()}
    accepted_cases = set()
    extra: dict[str, object] = {"early_moves": {}, "children": {}, "accepted_cases": accepted_cases}

    def prove(ctx: ProofContext) -> None:
        row, request, response = ctx.row, ctx.request, ctx.response
        action = row["action"]
        lease = leases[row["lease_id"]]
        if action == "accept_termination_proposal":
            accepted_cases.add(response["id"])
        early_moves = extra["early_moves"]
        assert isinstance(early_moves, dict)
        early_move_out = early_moves.get(row["lease_id"])

        if early_move_out and action in {"ended", "terminated", "complete_termination_case"}:
            if response.get("actualMoveOutOn") != early_move_out:
                raise ValueError("Lease closure differs from the recorded early move-out.")
        if action == "early_move_out":
            if (
                early_move_out is not None
                or not response.get("earlyMoveOutOn")
                or response["earlyMoveOutOn"] != request["payload"]["actualMoveOutOn"]
                or response.get("status") != "executed"
                or response.get("actualMoveOutOn") is not None
            ):
                raise ValueError("Invalid early move-out receipt.")
            early_moves[row["lease_id"]] = response["earlyMoveOutOn"]
        if action == "correct_move_out" and response.get("status") == "executed":
            if (
                early_move_out is None
                or response.get("actualMoveOutOn") is not None
                or response.get("earlyMoveOutOn") != request["payload"]["actualMoveOutOn"]
            ):
                raise ValueError("Invalid early move-out correction receipt.")
            early_moves[row["lease_id"]] = response["earlyMoveOutOn"]

        _prove_lease_timeline(connection, source_operations, ctx, lease, cases)

        _validate_lease_response(ctx, lease)
        if "terms" in response:
            children = extra["children"]
            assert isinstance(children, dict)
            children[lease["id"]] = response

    specs = {action: replace(spec, proof=prove) for action, spec in LEASE_COMMAND_SPECS.items()}
    config = ChainValidatorConfig(
        specs=specs,
        adapter=LEASE_RECEIPT_ADAPTER,
        request_validator=_validate_lease_request(leases, cases),
        owned_event_predicate=_is_owned_lease_event,
    )
    validate_command_chain(
        connection,
        config=config,
        storage=_LeaseReceiptStorage(),
        inputs=ValidationInputs(current_states=current_states, extra=extra),
    )
    children = extra["children"]
    assert isinstance(children, dict)
    _validate_children(connection, children)


def _validate_children(connection, children_by_lease: dict[str, dict]):
    charges_by_term: dict[str, list[LeaseTermRecurringCharge]] = {}
    for row in connection.exec_driver_sql(
        "SELECT * FROM lease_term_recurring_charges ORDER BY lease_term_id, sort_order, id"
    ).mappings():
        data = dict(row)
        data["prorate"] = bool(data["prorate"])
        charges_by_term.setdefault(data["lease_term_id"], []).append(
            LeaseTermRecurringCharge(**data)
        )

    for table, domain, key in (
        ("lease_term_versions", LeaseTerm, "terms"),
        ("lease_participants", LeaseParticipant, "participants"),
        ("lease_renewal_options", LeaseRenewalOption, "renewalOptions"),
    ):
        grouped: dict[str, list[dict]] = {}
        for row in connection.exec_driver_sql(f"SELECT * FROM {table}").mappings():
            if domain is LeaseTerm:
                record = LeaseTerm(
                    **row, recurring_charges=tuple(charges_by_term.get(row["id"], ()))
                )
            else:
                record = domain(**row)
            grouped.setdefault(row["lease_id"], []).append(record.to_dict())
        for lease_id, snapshot in children_by_lease.items():
            expected = sorted(snapshot[key], key=lambda item: item["id"])
            actual = sorted(grouped.get(lease_id, []), key=lambda item: item["id"])
            if expected != actual:
                raise ValueError("Current Lease children differ from command history.")


def _validate_columns(connection):
    table = LeaseCommandOperationModel.__table__
    inspector = inspect(connection)
    if not inspector.has_table(table.name):
        raise ValueError("Lease command receipts are missing.")
    columns = inspector.get_columns(table.name)
    if {column["name"] for column in columns} != set(table.columns.keys()):
        raise ValueError("Lease command columns differ.")
    for column in columns:
        expected = table.columns[column["name"]]
        if (
            bool(column["nullable"]) != expected.nullable
            or bool(column["primary_key"]) != expected.primary_key
            or str(column["type"]).upper() != str(expected.type).upper()
        ):
            raise ValueError("Lease command column definition differs.")
    return table, inspector


def _validate_lease_response(ctx: ProofContext, lease):
    row, response, after = ctx.row, ctx.response, ctx.after
    if response.get("leaseId", response["id"]) != lease["id"]:
        raise ValueError("Response belongs to another lease.")
    committed = _utc(row["created_at"], strict_isoformat=False)
    if _utc(response["updatedAt"], strict_isoformat=False) > committed:
        raise ValueError("Response timestamp follows commit.")
    assert after is not None
    if after.get("leaseRevision") != row["result_revision"] or (
        ctx.effective and after.get("updatedAt") != row["created_at"]
    ):
        raise ValueError("Lease effect revision differs.")
