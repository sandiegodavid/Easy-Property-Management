"""Reconstruct OWNER command revisions and immutable original-response history."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from sqlalchemy import select

from app.modules.owner_accounting.application.command_specs import OWNER_REPORT_COMMAND_SPECS
from app.modules.owner_accounting.domain.models import OwnerRentReport
from app.modules.owner_accounting.infrastructure.sqlalchemy_models import (
    OwnerRentReportModel,
    OwnerRentReportOperationModel,
)
from app.platform.command_history import (
    ChainValidatorConfig,
    CommandIdentityError,
    CommandSpec,
    validate_command_chain,
)
from app.platform.migration_errors import MigrationSchemaError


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


def _build_owner_proof(report_fields: tuple[str, ...]):
    def _prove(
        row: Mapping[str, object],
        _request: Mapping[str, object],
        response: Mapping[str, object],
        _before: Mapping[str, object] | None,
        after: Mapping[str, object] | None,
    ) -> None:
        if after is None or any(after[name] != response[name] for name in report_fields):
            raise ValueError("Owner original response and correlated audit differ.")
        if row["effective"] and after["updatedAt"] != row["created_at"]:
            raise ValueError("Owner command effect or timestamp differs.")

    return _prove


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
    report_fields = tuple(OwnerRentReport(**row).to_dict().keys() for row in [])
    if reports:
        first = next(iter(reports.values()))
        report_fields = tuple(first.keys())
    proof = _build_owner_proof(report_fields)
    specs: dict[str, CommandSpec] = {
        action: replace(spec, proof=proof) for action, spec in OWNER_REPORT_COMMAND_SPECS.items()
    }
    receipts = connection.execute(
        select(OwnerRentReportOperationModel.__table__).order_by(
            OwnerRentReportOperationModel.report_id,
            OwnerRentReportOperationModel.result_revision,
            OwnerRentReportOperationModel.effective.desc(),
            OwnerRentReportOperationModel.created_at,
            OwnerRentReportOperationModel.id,
        )
    ).mappings()
    config = ChainValidatorConfig(
        specs=specs,
        operation_entity_type="owner_rent_report_operation",
        aggregate_id_field="report_id",
        revision_field="reportRevision",
        snapshot_normalizer=_strip_verification_evidence,
        request_validator=_validate_owner_request,
    )
    validate_command_chain(
        connection,
        config=config,
        current_states=reports,
        receipts=receipts,
    )
