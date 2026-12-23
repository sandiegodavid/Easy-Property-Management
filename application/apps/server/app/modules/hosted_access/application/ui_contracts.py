"""H01.6 Operator Settings/recovery presentation contracts, not current auth grants."""

from typing import Annotated, Literal

from pydantic import Field, computed_field, model_validator

from app.modules.hosted_access.application.source_contracts import (
    PlanCode,
    Positive,
    SubscriptionLifecycle,
)
from app.modules.hosted_access.application.unit_capacity import available_units, excess_units
from app.modules.workspace.application.recovery_contracts import (
    WorkspaceRecoveryObservation,
    WorkspaceRecoveryResult,
)
from app.platform.hosted_contracts.authority import ObservationPage
from app.platform.hosted_contracts.operations import OperationOutcome, OperationState
from app.platform.hosted_contracts.ui_states import (
    Actions,
    StorageUsage,
    Gate,
    MaintenanceNotice,
    Preservation,
    Protection,
    Section,
)
from app.platform.hosted_contracts.values import (
    CanonicalId,
    Contract,
    Count,
    EpochMillis,
    EmailAddress,
    RequestHash,
    SafeCode,
    WorkspaceScope,
)


class SubscriptionUsage(Contract):
    access_allowed: bool
    plan: PlanCode
    lifecycle: SubscriptionLifecycle
    policy_revision: Positive
    policy_version: Positive
    max_units: Positive | None
    active_units: Count | None
    measured_at: EpochMillis | None
    overage_since: EpochMillis | None = None

    @model_validator(mode="after")
    def paired_measurement(self):
        if (self.active_units is None) != (self.measured_at is None):
            raise ValueError("Unit count and measurement time must be present together.")
        return self

    @computed_field
    @property
    def measurement_state(self) -> Literal["known", "unavailable"]:
        return "known" if self.active_units is not None else "unavailable"

    @computed_field
    @property
    def available_units(self) -> Count | None:
        if self.active_units is None or self.max_units is None:
            return None
        return available_units(self.active_units, self.max_units)

    @computed_field
    @property
    def overage(self) -> Count | None:
        if self.active_units is None:
            return None
        return excess_units(self.active_units, self.max_units)


class Settings(Contract):
    surface: Literal["operator_settings"] = "operator_settings"
    delivery_owner: Literal["H04"] = "H04"
    scope: WorkspaceScope
    subscription: SubscriptionUsage | None = None
    usage: Section[StorageUsage]
    protection: Section[Protection]
    support_contact: EmailAddress
    maintenance: Section[MaintenanceNotice]
    preservation: Preservation = Preservation()
    actions: Actions


class Recovery(Contract):
    surface: Literal["operator_recovery"] = "operator_recovery"
    delivery_owner: Literal["H05"] = "H05"
    scope: WorkspaceScope
    mode: Literal["normal", "recovery"]
    state: Literal[
        "unavailable", "choose_point", "confirm", "running", "outcome_unknown", "completed"
    ]
    availability_reason: SafeCode | None = None
    gates: Annotated[tuple[Gate, ...], Field(min_length=5, max_length=5)]
    catalog: Section[ObservationPage[WorkspaceRecoveryObservation]]
    selected_point_id: CanonicalId | None = None
    preview_id: CanonicalId | None = None
    exact_request_hash: RequestHash | None = None
    original_outcome: OperationOutcome[WorkspaceRecoveryResult] | None = None
    preservation: Preservation = Preservation()
    actions: Actions

    @model_validator(mode="after")
    def gated_recovery(self):
        required = {
            "current_identity",
            "qualified_engine",
            "verified_catalog",
            "runtime_ready",
            "strong_step_up",
        }
        checks = {gate.name: gate.state for gate in self.gates}
        if set(checks) != required:
            raise ValueError("Recovery gates must remain explicit and independent.")
        self._validate_availability(checks)
        if self.state in {"choose_point", "confirm"}:
            if self.catalog.state != "ready":
                raise ValueError("Restore selection/confirmation needs a fresh available catalog.")
            base = required - {"strong_step_up"}
            if any(checks[name] != "passed" for name in base):
                raise ValueError(
                    "Recovery cannot proceed without qualified current authority/runtime/catalog."
                )
        if self.state == "confirm":
            if checks["strong_step_up"] != "passed" or not all(
                (self.selected_point_id, self.preview_id, self.exact_request_hash)
            ):
                raise ValueError(
                    "Restore confirmation requires strong step-up and an exact point/preview/intent."
                )
        self._require_catalog_consistency()
        return self

    def _validate_availability(self, checks):
        if self.state == "unavailable":
            if not self.availability_reason:
                raise ValueError("Unavailable restore needs a safe explanation.")
        elif self.availability_reason is not None:
            raise ValueError("Available recovery cannot carry an unavailable reason.")
        if self.catalog.data is not None and checks["current_identity"] != "passed":
            raise ValueError("Catalog data requires current operator identity.")

    def _require_catalog_consistency(self):
        expected = {
            "running": {OperationState.PENDING, OperationState.RUNNING},
            "outcome_unknown": {OperationState.UNKNOWN},
            "completed": {OperationState.SUCCEEDED},
        }
        if self.state in expected and (
            self.original_outcome is None or self.original_outcome.state not in expected[self.state]
        ):
            raise ValueError("Restore progress must retain its original scoped operation.")
        if self.original_outcome is not None and self.exact_request_hash is not None:
            if self.original_outcome.operation.request_hash != self.exact_request_hash:
                raise ValueError(
                    "Restore progress must retain its exact original confirmed intent."
                )
        if (
            self.original_outcome is not None
            and self.original_outcome.operation.scope != self.scope
        ):
            raise ValueError("Recovery cannot display another workspace's operation.")
        if self.catalog.data is not None and self.catalog.data.continuation is not None:
            if self.catalog.data.continuation.context.scope != self.scope:
                raise ValueError("Recovery continuation must remain in the owning workspace.")
