"""Reconstruct OWNER command revisions and immutable original-response history."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from sqlalchemy import select

from app.modules.owner_accounting.application.command_specs import (
    OWNER_REPORT_COMMAND_SPECS,
    OWNER_REPORT_RECEIPT_ADAPTER,
)
from app.modules.owner_accounting.domain.models import OwnerRentReport
from app.modules.owner_accounting.infrastructure.sqlalchemy_models import (
    OwnerRentReportModel,
    OwnerRentReportOperationModel,
)
from app.platform.command_history import (
    ChainValidatorConfig,
    CommandIdentityError,
    CommandSpec,
    ProofContext,
    ValidationInputs,
    validate_command_chain,
)
from app.platform.migration_errors import MigrationSchemaError

_REPORT_FIELDS: tuple[str, ...] = tuple(
    field.split("_")[0] + "".join(part.title() for part in field.split("_")[1:])
    for field in OwnerRentReport.__dataclass_fields__
)


class _OwnerReportReceiptStorage:
    def load_ordered_receipts(self, connection):
        return connection.execute(
            select(OwnerRentReportOperationModel.__table__).order_by(
                OwnerRentReportOperationModel.report_id,
                OwnerRentReportOperationModel.result_revision,
                OwnerRentReportOperationModel.effective.desc(),
                OwnerRentReportOperationModel.created_at,
                OwnerRentReportOperationModel.id,
            )
        ).mappings()


def _strip_verification_evidence(snapshot: dict[str, object]) -> dict[str, object]:
    snapshot.pop("verificationEvidence", None)
    return snapshot


def _validate_owner_request(
    row: Mapping[str, object],
    request: Mapping[str, object],
    response: Mapping[str, object],
) -> None:
    if (
        set(request) != {"action", "reportId", "expectedRevision", "payload"}
        or request["action"] != row["action"]
        or request["reportId"] != (None if row["action"] == "create" else row["report_id"])
        or request["expectedRevision"] != row["expected_revision"]
        or response["operationId"] != row["id"]
        or response["id"] != row["report_id"]
        or response["reportRevision"] != row["result_revision"]
    ):
        raise ValueError("Owner command request or result was rewritten.")


def _prove_owner_report(ctx: ProofContext) -> None:
    if ctx.raw_after is None or any(
        ctx.raw_after[name] != ctx.response[name] for name in _REPORT_FIELDS
    ):
        raise ValueError("Owner original response and correlated audit differ.")
    if ctx.effective and ctx.raw_after["updatedAt"] != ctx.row["created_at"]:
        raise ValueError("Owner command effect or timestamp differs.")


def validate_owner_commands(connection) -> None:
    try:
        _validate(connection)
    except (CommandIdentityError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise MigrationSchemaError(f"Owner report command history is invalid: {error}") from error


def _validate(connection) -> None:
    reports = {
        row["id"]: OwnerRentReport(**row).to_dict()
        for row in connection.execute(select(OwnerRentReportModel.__table__)).mappings()
    }
    specs: dict[str, CommandSpec] = {
        action: replace(spec, proof=_prove_owner_report)
        for action, spec in OWNER_REPORT_COMMAND_SPECS.items()
    }
    config = ChainValidatorConfig(
        specs=specs,
        adapter=OWNER_REPORT_RECEIPT_ADAPTER,
        snapshot_normalizer=_strip_verification_evidence,
        request_validator=_validate_owner_request,
    )
    validate_command_chain(
        connection,
        config=config,
        storage=_OwnerReportReceiptStorage(),
        inputs=ValidationInputs(current_states=reports),
    )
