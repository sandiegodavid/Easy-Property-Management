"""Application ports for atomic portfolio changes."""

from __future__ import annotations

from collections.abc import Callable, Collection
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol, TypedDict, TypeVar, Unpack

from app.modules.parties.domain.models import PartyContactMethod
from app.modules.portfolio.domain.models import (
    Party,
    Property,
    PropertyOwnership,
    Space,
    SpaceAvailability,
    SpaceOccupancyPeriod,
)

Result = TypeVar("Result")

PropertyView = tuple[Property, list[PropertyOwnership], dict[str, Party], list[Space]]


@dataclass(frozen=True)
class RentalLabel:
    property_id: str
    property_name: str
    rental_name: str
    time_zone: str | None = None


class PortfolioContextReader(Protocol):
    """Transaction-aware property, space, and ownership context reads."""

    def property_names(self, connection: Any, property_ids: Collection[str]) -> dict[str, str]: ...

    def context_for_space(self, connection: Any, space_id: str) -> dict[str, object] | None: ...
    def contexts_for_spaces(
        self, connection: Any, space_ids: Collection[str]
    ) -> dict[str, dict[str, object]]: ...
    def context_for_property_space(
        self, connection: Any, property_id: str, space_id: str | None
    ) -> dict[str, object] | None: ...
    def contexts_for_property_spaces(
        self, connection: Any, references: Collection[tuple[str, str | None]]
    ) -> dict[tuple[str, str | None], dict[str, object]]: ...
    def party_owned_property_on(
        self, connection: Any, property_id: str, party_id: str, on: str
    ) -> bool: ...
    def ownership_subject_kinds_on(
        self, connection: Any, property_id: str, on: str
    ) -> set[tuple[str, str | None]]: ...


class AddressTimeZoneResolver(Protocol):
    """Resolves a structured local address without contacting an external service."""

    def resolve(
        self,
        *,
        address_line_1: str,
        city: str,
        region: str | None,
        postal_code: str | None,
        country_code: str,
    ) -> str: ...


class PartyRoleActivityGuard(Protocol):
    def conflict(self, connection: Any, party_id: str) -> str | None: ...


class PropertyArchiveGuard(Protocol):
    def conflict(self, connection: Any, property_id: str) -> str | None: ...


class RentalArchiveGuard(Protocol):
    def signed_leases(self, connection: Any, space_ids: list[str]) -> dict[str, list[str]]: ...


class PortfolioConflictError(RuntimeError):
    """The requested change conflicts with concurrent or source-owned state."""

    def __init__(
        self,
        message: str,
        *,
        current_status: dict[str, object] | None = None,
        code: Literal[
            "portfolio_conflict",
            "portfolio_status_payload_conflict",
            "portfolio_status_revision_conflict",
            "portfolio_status_lifecycle_conflict",
            "portfolio_inventory_payload_conflict",
            "portfolio_inventory_revision_conflict",
        ] = "portfolio_conflict",
    ) -> None:
        super().__init__(message)
        self.current_status = current_status
        self.code = code


class PortfolioTransaction(Protocol):
    def active_unit_count(self) -> int: ...
    def unit_breakdown(self, offset: int, revision: str | None) -> dict[str, object]: ...
    def status_summary(
        self, as_of: datetime, property_id: str | None = None
    ) -> dict[str, int | str | None]: ...
    def inventory_operation(
        self, *, operation_id: str | None = None, idempotency_key: str | None = None
    ) -> dict[str, object] | None: ...
    def insert_inventory_operation(self, operation: dict[str, object]) -> None: ...
    def get_property(self, property_id: str) -> Property | None: ...
    def properties_at_address(self, property: Property) -> list[Property]: ...
    def get_party(self, party_id: str) -> Party | None: ...
    def all_ownerships(self, property_id: str) -> list[PropertyOwnership]: ...
    def ownerships_at(self, property_id: str, when: str) -> list[PropertyOwnership]: ...
    def future_ownerships(self, property_id: str, after: str) -> list[PropertyOwnership]: ...
    def property_archive_conflicts(self, property_id: str) -> list[str]: ...
    def signed_leases(self, space_ids: list[str]) -> dict[str, list[str]]: ...
    def insert_party(self, party: Party) -> None: ...
    def insert_party_contacts(self, contacts: list[PartyContactMethod]) -> None: ...
    def insert_property(self, property: Property) -> None: ...
    def replace_property(self, property: Property) -> None: ...
    def insert_ownership(self, ownership: PropertyOwnership) -> None: ...
    def end_ownership(self, ownership: PropertyOwnership) -> None: ...
    def get_space(self, space_id: str) -> Space | None: ...
    def spaces(self, property_id: str, *, active_only: bool = False) -> list[Space]: ...
    def insert_space(self, space: Space) -> None: ...
    def replace_space(self, space: Space) -> None: ...
    def occupancy_periods(self, space_id: str) -> list[SpaceOccupancyPeriod]: ...
    def availability(self, space_id: str) -> SpaceAvailability | None: ...
    def insert_occupancy_period(self, period: SpaceOccupancyPeriod) -> None: ...
    def replace_occupancy_period(self, period: SpaceOccupancyPeriod) -> None: ...
    def insert_availability(self, availability: SpaceAvailability) -> None: ...
    def replace_availability(self, availability: SpaceAvailability) -> None: ...
    def status_operation(self, idempotency_key: str) -> dict[str, object] | None: ...
    def status_operation_by_id(self, operation_id: str) -> dict[str, object] | None: ...
    def insert_status_operation(self, operation: dict[str, object]) -> None: ...
    def property_page_ids(
        self, **inputs: Unpack[PropertyPageIdsInputs]
    ) -> tuple[list[str], int]: ...
    def property_time_zones(self) -> set[str]: ...
    def property_views_for_ids(
        self, property_ids: list[str]
    ) -> list[tuple[Property, list[PropertyOwnership], dict[str, Party], list[Space]]]: ...
    def space_statuses(
        self, space_ids: list[str]
    ) -> tuple[dict[str, list[SpaceOccupancyPeriod]], dict[str, SpaceAvailability]]: ...
    def record_change(self, **inputs: Unpack[AuditEntry]) -> None: ...


StageCapacity = Callable[[Callable[[], int]], Callable[[], None]]
InventoryAdmission = Callable[[], AbstractContextManager[StageCapacity | None]]


class PortfolioUnitOfWork(Protocol):
    inventory_admission: InventoryAdmission | None

    def write(self, operation: Callable[[PortfolioTransaction], Result]) -> Result: ...
    def read(self, operation: Callable[[PortfolioTransaction], Result]) -> Result: ...
    def get_property(self, property_id: str) -> Property | None: ...
    def get_space(self, space_id: str) -> Space | None: ...
    def ownerships(self, property_id: str) -> list[PropertyOwnership]: ...
    def spaces(self, property_id: str, *, active_only: bool = False) -> list[Space]: ...
    def parties(self, *, active_only: bool = False) -> list[Party]: ...
    def space_statuses(
        self, space_ids: list[str]
    ) -> tuple[dict[str, list[SpaceOccupancyPeriod]], dict[str, SpaceAvailability]]: ...


class PropertyPageIdsInputs(TypedDict):
    status: str | None
    ownership_context: str | None
    occupancy: str | None
    availability: str | None
    needs_attention: bool | None
    local_days: dict[str, str]
    cursor: tuple[str, str] | None
    limit: int


class AuditEntry(TypedDict):
    entity_type: str
    entity_id: str
    action: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str
    correlation_id: str
