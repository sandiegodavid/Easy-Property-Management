"""Validate immutable financial receipt history at open, export, and restore."""

from collections.abc import Mapping
from dataclasses import replace
from json import loads

from app.modules.finance.application.command_specs import (
    FINANCE_CORE_COMMAND_SPECS,
    FINANCE_RECEIPT_ADAPTER,
)
from app.modules.finance.application.commands import (
    SCOPE_REVISION_FIELDS,
    FinanceCommandIdentity,
    FinanceScope,
    canonical_uuid,
)
from app.modules.finance.domain.models import FinanceError
from app.modules.finance.infrastructure.command_models import (
    FINANCE_COMMAND_TRIGGERS,
    FinanceCommandOperationModel,
    FinanceCommandRevisionModel,
)
from app.modules.finance.infrastructure.consumer_command_validation import validate_consumer_result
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
from sqlalchemy import select, text

_RENT_CORE_ACTIONS = frozenset(
    {
        "synchronize_expectations",
        "ensure_rent_schedule",
        "record_receipt",
        "void_receipt",
        "return_nsf",
        "void_expectation",
        "review_timeliness",
        "create_adjustment",
        "void_adjustment",
        "apply_credit",
    }
)


class _FinanceReceiptStorage:
    def load_ordered_receipts(self, connection):
        return connection.execute(
            select(FinanceCommandOperationModel.__table__).order_by(
                FinanceCommandOperationModel.sequence
            )
        ).mappings()


def _normalise(value: str) -> str:
    return " ".join(value.strip().split()).lower()


def validate_finance_commands(connection) -> None:
    try:
        _triggers(connection)
        _history(connection)
    except (FinanceError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError(f"Financial command history is invalid: {error}") from error


def _triggers(connection):
    actual = dict(
        connection.execute(
            text(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name NOT LIKE 'epm_closed_%' AND tbl_name = 'finance_command_operations'"
            )
        ).all()
    )
    if {key: _normalise(value) for key, value in actual.items()} != {
        key: _normalise(value) for key, value in FINANCE_COMMAND_TRIGGERS.items()
    }:
        raise ValueError("Financial command receipts must be append-only.")


def _is_owned_finance_event(event: Mapping[str, object]) -> bool:
    return event["entity_type"] in {"finance_command_operation", "finance_command_scope"}


def _validate_finance_request(row, request, response) -> None:
    canonical_uuid(row["target_id"])
    if set(request) != {
        "scopeKind",
        "scopeId",
        "action",
        "targetId",
        "expectedRevision",
        "payload",
    }:
        raise ValueError("Financial request shape differs.")
    key = (row["scope_kind"], row["scope_id"])
    identity = FinanceCommandIdentity(
        FinanceScope(request["scopeKind"], request["scopeId"]),
        request["action"],
        request["targetId"],
        request["expectedRevision"],
        row["idempotency_key"],
        request["payload"],
    )
    if (
        identity.request_json != row["request_json"]
        or (identity.scope.kind, identity.scope.id) != key
        or identity.action != row["action"]
        or identity.target_id != row["target_id"]
        or identity.expected_revision != row["expected_revision"]
    ):
        raise ValueError("Financial command payload was rewritten.")
    rev_field = SCOPE_REVISION_FIELDS[key[0]]
    if (
        type(response.get(rev_field)) is not int
        or response[rev_field] != row["result_revision"]
        or response.get("operationId") != row["id"]
    ):
        raise ValueError("Financial revision chain or original result is invalid.")


def _history(connection):
    _required_roots(connection)
    scopes = {}
    for row in connection.execute(select(FinanceCommandRevisionModel.__table__)).mappings():
        _utc(row["updated_at"])
        scopes[(row["scope_kind"], row["scope_id"])] = {
            "scope_kind": row["scope_kind"],
            "scope_id": row["scope_id"],
            "revision": row["revision"],
            "updated_at": row["updated_at"],
        }

    def prove(ctx: ProofContext) -> None:
        row, response, prior, after = ctx.row, ctx.response, ctx.previous, ctx.after
        receipt = {key: value for key, value in row.items() if key != "sequence"}
        business_events = [
            ev for ev in ctx.correlated_events if ev["entity_type"] != "finance_command_scope"
        ]
        if receipt["scope_kind"] == "rent_ledger" and receipt["action"] in _RENT_CORE_ACTIONS:
            _rent_result(receipt, response, business_events)
        else:
            validate_consumer_result(connection, receipt, response, business_events)
        expected_state = {
            "scope_kind": receipt["scope_kind"],
            "scope_id": receipt["scope_id"],
            "revision": receipt["result_revision"],
            "updated_at": receipt["created_at"]
            if prior is None or ctx.effective
            else prior["updated_at"],
        }
        if after != expected_state:
            raise ValueError("Correlated financial command audit history is invalid.")

    specs = {
        action_key: replace(spec, proof=prove)
        for action_key, spec in FINANCE_CORE_COMMAND_SPECS.items()
    }
    config = ChainValidatorConfig(
        specs=specs,
        adapter=FINANCE_RECEIPT_ADAPTER,
        request_validator=_validate_finance_request,
        owned_event_predicate=_is_owned_finance_event,
    )
    validate_command_chain(
        connection,
        config=config,
        storage=_FinanceReceiptStorage(),
        inputs=ValidationInputs(current_states=scopes),
    )


def _required_roots(connection):
    for table, kind, action in (
        ("expenses", "expense", "record_expense"),
        ("security_deposit_accounts", "deposit_account", "create_account"),
    ):
        missing = connection.execute(
            text(
                f"SELECT 1 FROM {table} root WHERE NOT EXISTS ("
                "SELECT 1 FROM finance_command_operations operation WHERE operation.scope_kind=:kind "
                "AND operation.scope_id=root.id AND operation.action=:action AND operation.expected_revision=0) LIMIT 1"
            ),
            {"kind": kind, "action": action},
        ).first()
        if missing:
            raise ValueError("Financial aggregate is missing its creation command.")
    if connection.execute(
        text(
            "SELECT 1 FROM prepaid_check_operations legacy LEFT JOIN finance_command_operations operation "
            "ON operation.id=legacy.id AND operation.idempotency_key=legacy.idempotency_key "
            "AND operation.correlation_id=legacy.correlation_id "
            "AND operation.action=legacy.action || '_prepaid_check' WHERE operation.id IS NULL LIMIT 1"
        )
    ).first():
        raise ValueError("Prepaid history is missing its shared-ledger command.")


def _rent_result(receipt, response, events):
    action = _validate_rent_response(receipt, response)
    if action in {"synchronize_expectations", "ensure_rent_schedule"}:
        expected = _schedule_events(action, receipt, response)
    else:
        if response["leaseId"] != receipt["scope_id"] or not receipt["effective"]:
            raise ValueError("Financial mutation must belong to its Lease and be effective.")
        if action == "record_receipt":
            expected = _receipt_events(receipt, response)
        elif action in {"void_receipt", "return_nsf", "void_expectation"}:
            if (
                response["id"] != receipt["target_id"]
                or response["voidedAt"] != receipt["created_at"]
            ):
                raise ValueError("Void result differs from the committed command.")
            entity = (
                "rent_receipt" if action in {"void_receipt", "return_nsf"} else "rent_expectation"
            )
            audit_action = "returned_nsf" if action == "return_nsf" else "voided"
            expected = {(entity, response["id"], audit_action)}
        elif action == "apply_credit":
            expected = {
                ("rent_receipt_allocation", item["id"], "created")
                for item in response["allocations"]
            }
            if not expected:
                raise ValueError("Credit application must create at least one allocation.")
        elif action in {"create_adjustment", "void_adjustment"}:
            expected = _adjustment_events(action, events)
        else:
            expected = _review_events(events, receipt, response)
    actual = {(event["entity_type"], event["entity_id"], event["action"]) for event in events}
    if actual != expected or len(events) != len(expected):
        raise ValueError("Correlated financial business audit evidence is incomplete.")
    _validate_rent_history(action, events, receipt, response)


def _validate_rent_response(receipt, response):
    from app.modules.finance.api.router import (
        ApplyCreditMutationResponse,
        EnsureScheduleResponse,
        ExpectationMutationResponse,
        ReceiptMutationResponse,
        SynchronizeResponse,
    )

    action = receipt["action"]
    model = {
        "synchronize_expectations": SynchronizeResponse,
        "ensure_rent_schedule": EnsureScheduleResponse,
        "apply_credit": ApplyCreditMutationResponse,
        "record_receipt": ReceiptMutationResponse,
        "void_receipt": ReceiptMutationResponse,
        "return_nsf": ReceiptMutationResponse,
    }.get(action, ExpectationMutationResponse)
    model.model_validate(response)
    return action


def _schedule_events(action, receipt, response):
    items = response["items"]
    coverage = response.get("coverageExtensions", [])
    if bool(items or coverage) != bool(receipt["effective"]) or any(
        item["leaseId"] != receipt["scope_id"] for item in items
    ):
        raise ValueError("Synchronization effect or Lease identity differs.")
    if action == "ensure_rent_schedule" and (
        response["leaseId"] != receipt["scope_id"]
        or response["createdCount"] != len(items)
        or (response["status"] == "synchronized") != bool(receipt["effective"])
        or response["needsTrackingStart"] != (response["status"] == "needs_tracking_start")
    ):
        raise ValueError("Schedule ensure result is inconsistent.")
    expected = {("rent_expectation", item["id"], "created") for item in items}
    expected.update(("rent_coverage_extension", item["id"], "created") for item in coverage)
    return expected


def _receipt_events(receipt, response):
    if response["idempotencyKey"] != receipt["idempotency_key"] or response["voidedAt"] is not None:
        raise ValueError("Receipt creation result is invalid.")
    outcomes = response.get("periodOutcomes", [])
    if "periodOutcomes" in response and (
        len(outcomes) != len(response["allocations"])
        or {item["expectationId"] for item in outcomes}
        != {item["expectationId"] for item in response["allocations"]}
        or any(
            (item["periodStartsOn"], item["periodEndsOn"])
            != (
                allocation["expectationPeriodStartsOn"],
                allocation["expectationPeriodEndsOn"],
            )
            for item in outcomes
            for allocation in response["allocations"]
            if item["expectationId"] == allocation["expectationId"]
        )
    ):
        raise ValueError("Receipt period outcomes differ from its allocations.")
    expected = {("rent_receipt", response["id"], "recorded")} | {
        ("rent_receipt_allocation", item["id"], "created") for item in response["allocations"]
    }
    return expected


def _adjustment_events(action, events):
    expected = {(event["entity_type"], event["entity_id"], event["action"]) for event in events}
    want_action = "created" if action == "create_adjustment" else "voided"
    if len(expected) != 1 or next(iter(expected))[::2] != (
        "rent_expectation_adjustment",
        want_action,
    ):
        raise ValueError("Rent adjustment history is invalid.")
    return expected


def _review_events(events, receipt, response):
    if response["id"] != receipt["target_id"]:
        raise ValueError("Review target differs from the committed command.")
    expected = {(event["entity_type"], event["entity_id"], event["action"]) for event in events}
    if len(expected) != 1 or next(iter(expected))[::2] != (
        "rent_expectation_timeliness_review",
        "recorded",
    ):
        raise ValueError("Timeliness review history is invalid.")
    return expected


def _validate_rent_history(action, events, receipt, response):
    for event in events:
        after = loads(event["after_snapshot"])
        if after.get("id") != event["entity_id"]:
            raise ValueError("Financial audit record identity differs.")
        if event["entity_type"] in {"rent_expectation", "rent_receipt"}:
            _validate_charge_history(action, after, event, receipt, response)
        elif event["entity_type"] == "rent_expectation_adjustment":
            _validate_adjustment_history(after, event, receipt)
        elif event["entity_type"] == "rent_coverage_extension":
            view = next(
                item for item in response["coverageExtensions"] if item["id"] == event["entity_id"]
            )
            if view != after or event["before_snapshot"] is not None:
                raise ValueError("Original rent coverage result differs from its audit.")
        elif event["entity_type"] == "rent_receipt_allocation":
            allocation = next(
                item for item in response["allocations"] if item["id"] == event["entity_id"]
            )
            if any(
                after.get(field) != allocation[field]
                for field in ("receiptId", "expectationId", "amountMinor", "createdAt")
            ):
                raise ValueError("Allocation result differs from its correlated audit.")
        elif (
            after.get("expectationId") != receipt["target_id"]
            or after.get("createdAt") != receipt["created_at"]
        ):
            raise ValueError("Review result differs from its correlated audit.")


def _validate_charge_history(action, after, event, receipt, response):
    if after.get("leaseId") != receipt["scope_id"]:
        raise ValueError("Financial audit belongs to another Lease.")
    view = (
        next(item for item in response["items"] if item["id"] == event["entity_id"])
        if action in {"synchronize_expectations", "ensure_rent_schedule"}
        else response
    )
    if any(view[field] != value for field, value in after.items() if field in view):
        raise ValueError("Original financial result differs from its business audit.")
    if event["action"] in {"created", "recorded"} and event["before_snapshot"] is not None:
        raise ValueError("Creation audit cannot have an existing before-state.")
    if event["action"] in {"voided", "returned_nsf"}:
        before = loads(event["before_snapshot"])
        if (
            before.get("id") != event["entity_id"]
            or before.get("voidedAt") is not None
            or after.get("voidReason") != loads(receipt["request_json"])["payload"]["reason"]
        ):
            raise ValueError("Void business audit transition is invalid.")


def _validate_adjustment_history(after, event, receipt):
    if after.get("leaseId") != receipt["scope_id"]:
        raise ValueError("Adjustment audit belongs to another Lease.")
    if event["action"] == "created" and event["before_snapshot"] is not None:
        raise ValueError("Adjustment creation audit cannot have a before-state.")
    if event["action"] == "voided":
        before = loads(event["before_snapshot"])
        if (
            before.get("id") != event["entity_id"]
            or before.get("voidedAt") is not None
            or after.get("voidReason") != loads(receipt["request_json"])["payload"]["reason"]
        ):
            raise ValueError("Adjustment void business audit transition is invalid.")
