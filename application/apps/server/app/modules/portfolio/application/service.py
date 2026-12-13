"""Portfolio ownership-context commands and rules."""

from __future__ import annotations

import re
import unicodedata
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime
from json import dumps, loads
from typing import TypedDict, Unpack
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.parties.application.ports import PartyReadOperations
from app.modules.parties.application.service import (
    ContactMethodCommand,
    PartyCreateCommand,
    PartyFactory,
    SharedPartyFactory,
    prepare_contact_methods,
)
from app.modules.portfolio.application.inventory_command_specs import (
    INVENTORY_COMMAND_SPECS,
    INVENTORY_RECEIPT_ADAPTER,
)
from app.modules.portfolio.application.inventory_commands import (
    InventoryCommand,
    address_time_zone_changed,
    canonical_json,
    fingerprint,
    inventory_state,
)
from app.modules.portfolio.application.ports import (
    AddressTimeZoneResolver,
    PortfolioConflictError,
    PortfolioTransaction,
    PortfolioUnitOfWork,
    PropertyView,
)
from app.modules.portfolio.application.status_read_model import (
    space_status_snapshot,
    space_status_view,
)
from app.modules.portfolio.domain.models import (
    Party,
    Property,
    PropertyOwnership,
    Space,
    SpaceAvailability,
    SpaceOccupancyPeriod,
    active_on,
    ownership_context,
    validate_ownership_shares,
)
from app.platform.command_history import EmittedAudit, SpecAuditScope, VariantContext
from app.platform.keyword_inputs import validate_keywords


class PortfolioError(RuntimeError):
    pass


class PortfolioNotFoundError(PortfolioError):
    pass


class PropertyDuplicateReview(PortfolioError):
    def __init__(self, candidates: list[Property], token: str) -> None:
        super().__init__("An existing property has this address. Review the match before saving.")
        self.candidates = candidates
        self.token = token


_PAST_AVAILABILITY_DATE = (
    "A leasing date cannot be in the past. Choose today or a future date for Available later."
)


@dataclass(frozen=True)
class OwnershipInput:
    owner_kind: str
    party_id: str | None = None
    inline_party: "PartyCreateCommand | None" = None
    inline_contacts: tuple[ContactMethodCommand, ...] = ()
    share_basis_points: int | None = None

    def __post_init__(self) -> None:
        if self.share_basis_points is not None and (
            type(self.share_basis_points) is not int or not 1 <= self.share_basis_points <= 10000
        ):
            raise PortfolioError(
                "Ownership share must be greater than 0% and at most 100%, with at most two decimal places."
            )
        if (
            not isinstance(self.inline_contacts, tuple)
            or len(self.inline_contacts) > 100
            or not all(isinstance(item, ContactMethodCommand) for item in self.inline_contacts)
            or (self.inline_contacts and self.inline_party is None)
        ):
            raise PortfolioError(
                "Contact methods require a new inline owner and are limited to 100."
            )
        if self.owner_kind not in {"local_operator", "client_owner"}:
            raise PortfolioError("Ownership kind must be local_operator or client_owner.")
        if self.owner_kind == "local_operator" and (
            self.party_id is not None or self.inline_party is not None
        ):
            raise PortfolioError("Local-operator ownership cannot name a party.")
        if self.owner_kind == "client_owner" and (
            (self.party_id is None) == (self.inline_party is None)
        ):
            raise PortfolioError(
                "Client-owner ownership requires exactly one saved or inline party."
            )
        if self.party_id is not None and (
            not isinstance(self.party_id, str) or not self.party_id.strip()
        ):
            raise PortfolioError("Client-owner ownership requires a nonblank party ID.")
        if self.inline_party is not None and not isinstance(self.inline_party, PartyCreateCommand):
            raise PortfolioError("Inline client owner must be a valid party command.")
        if isinstance(self.party_id, str) and self.party_id != self.party_id.strip():
            object.__setattr__(self, "party_id", self.party_id.strip())


@dataclass(frozen=True)
class PropertyCreateCommand:
    display_name: str
    address_line_1: str
    city: str
    country_code: str
    property_type: str
    ownerships: tuple[OwnershipInput, ...]
    address_line_2: str | None = None
    region: str | None = None
    postal_code: str | None = None
    notes: str | None = None
    inventory_layout: str | None = None
    spaces: tuple["SpaceCreateCommand", ...] | None = None
    time_zone: str | None = None

    def __post_init__(self) -> None:
        for field, value in _normalize_property_identity(self).items():
            object.__setattr__(self, field, value)
        _validate_ownerships(self.ownerships)
        property_type, layout, spaces = _validate_inventory(
            self.property_type,
            self.inventory_layout,
            self.spaces,
        )
        object.__setattr__(self, "property_type", property_type)
        object.__setattr__(self, "inventory_layout", layout)
        object.__setattr__(self, "spaces", spaces)


@dataclass(frozen=True)
class SpaceCreateCommand:
    display_name: str
    suite_or_floor: str | None = None
    notes: str | None = None
    initial_occupancy: "OccupancyCommand | None" = None
    initial_availability: "AvailabilityCommand | None" = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "display_name", _required(self.display_name, "Space name", 120))
        object.__setattr__(
            self, "suite_or_floor", _optional(self.suite_or_floor, "Suite or floor", 80)
        )
        object.__setattr__(self, "notes", _optional(self.notes, "Space notes", 4000))
        if self.initial_occupancy is not None and not isinstance(
            self.initial_occupancy, OccupancyCommand
        ):
            raise PortfolioError("Initial occupancy must be a valid occupancy command.")
        if self.initial_availability is not None and not isinstance(
            self.initial_availability, AvailabilityCommand
        ):
            raise PortfolioError("Initial availability must be a valid availability command.")


@dataclass(frozen=True)
class OccupancyCommand:
    occupancy_status: str
    effective_on: str
    note: str | None = None

    def __post_init__(self) -> None:
        if self.occupancy_status not in {"occupied", "vacant", "unknown"}:
            raise PortfolioError("Occupancy status is invalid.")
        object.__setattr__(self, "effective_on", _date(self.effective_on))
        object.__setattr__(self, "note", _optional(self.note, "Occupancy note", 1000))


@dataclass(frozen=True)
class AvailabilityCommand:
    availability_status: str
    available_on: str | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        if self.availability_status not in {
            "available_now",
            "available_on",
            "not_available",
            "unknown",
        }:
            raise PortfolioError("Leasing status is invalid.")
        if self.availability_status == "available_on":
            if self.available_on is None:
                raise PortfolioError('"Available later" requires a date.')
            object.__setattr__(self, "available_on", _date(self.available_on))
        elif self.available_on is not None:
            raise PortfolioError('Only "Available later" may include a date.')
        object.__setattr__(self, "note", _optional(self.note, "Availability note", 1000))


@dataclass(frozen=True)
class SpaceClassificationCommand:
    occupancy: OccupancyCommand | None = None
    availability: AvailabilityCommand | None = None

    def __post_init__(self) -> None:
        if self.occupancy is None and self.availability is None:
            raise PortfolioError("Classification requires occupancy or availability.")
        if self.occupancy is not None and not isinstance(self.occupancy, OccupancyCommand):
            raise PortfolioError("Classification occupancy is invalid.")
        if self.availability is not None and not isinstance(self.availability, AvailabilityCommand):
            raise PortfolioError("Classification availability is invalid.")
        if self.occupancy is not None and self.occupancy.occupancy_status == "unknown":
            raise PortfolioError("Classification occupancy must be occupied or vacant.")
        if self.availability is not None and self.availability.availability_status == "unknown":
            raise PortfolioError("Classification availability must select a known status.")


@dataclass(frozen=True)
class OccupancyCorrectionCommand:
    occupancy: OccupancyCommand
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.occupancy, OccupancyCommand):
            raise PortfolioError("Occupancy correction requires a valid occupancy value.")
        object.__setattr__(self, "reason", _required(self.reason, "Correction reason", 1000))


@dataclass(frozen=True)
class SpaceUpdateCommand:
    display_name: str
    suite_or_floor: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "display_name", _required(self.display_name, "Space name", 120))
        object.__setattr__(
            self, "suite_or_floor", _optional(self.suite_or_floor, "Suite or floor", 80)
        )
        object.__setattr__(self, "notes", _optional(self.notes, "Space notes", 4000))


@dataclass(frozen=True)
class PropertyUpdateCommand:
    display_name: str
    address_line_1: str
    city: str
    country_code: str
    address_line_2: str | None = None
    region: str | None = None
    postal_code: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        for field, value in _normalize_property_identity(self).items():
            object.__setattr__(self, field, value)


class PortfolioService:
    def __init__(
        self,
        unit_of_work: PortfolioUnitOfWork,
        party_factory: PartyFactory | None = None,
        party_reads: PartyReadOperations | None = None,
        time_zone_resolver: AddressTimeZoneResolver | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.unit_of_work = unit_of_work
        self.party_factory = party_factory or SharedPartyFactory()
        self.party_reads = party_reads
        if time_zone_resolver is None:
            raise PortfolioError("A local address time-zone resolver is required.")
        self.time_zone_resolver = time_zone_resolver
        self._clock = now or (lambda: datetime.now(UTC))

    def create_party(self, command: PartyCreateCommand) -> Party:
        now, correlation_id = _now(), str(uuid4())
        party = self.party_factory.create(command, now)

        def write(transaction: PortfolioTransaction) -> Party:
            transaction.insert_party(party)
            transaction.record_change(
                entity_type="party",
                entity_id=party.id,
                action="created",
                before=None,
                after=party.to_dict(),
                reason="party_created",
                correlation_id=correlation_id,
            )
            return party

        return self.unit_of_work.write(write)

    def create_property(
        self,
        command: PropertyCreateCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
        duplicate_review_token: str | None = None,
    ) -> dict[str, object]:
        _validate_us_postal_code(command.country_code, command.postal_code)
        as_of, correlation_id = self._instant(), str(uuid4())
        now = as_of.isoformat()
        time_zone = self._time_zone_for(command)
        property = Property(
            id=str(uuid4()),
            display_name=command.display_name,
            address_line_1=command.address_line_1,
            address_line_2=command.address_line_2,
            city=command.city,
            region=command.region,
            postal_code=command.postal_code,
            country_code=command.country_code,
            time_zone=time_zone,
            notes=command.notes,
            status="active",
            created_at=now,
            updated_at=now,
            archived_at=None,
            property_type=command.property_type,
            inventory_layout=command.inventory_layout,
        )

        def write(transaction: PortfolioTransaction) -> Property:
            if duplicate_review_token is not None:
                candidates = transaction.properties_at_address(property)
                if candidates:
                    token = fingerprint(
                        canonical_json([(item.id, item.property_revision) for item in candidates])
                    )
                    if token != duplicate_review_token:
                        raise PropertyDuplicateReview(candidates, token)
            ownership_inputs = self._resolve_ownership_inputs(
                transaction, command.ownerships, correlation_id, now
            )
            transaction.insert_property(property)
            transaction.record_change(
                entity_type="property",
                entity_id=property.id,
                action="created",
                before=None,
                after=property.to_dict(),
                reason="property_created",
                correlation_id=correlation_id,
            )
            effective_on = as_of.astimezone(ZoneInfo(property.time_zone)).date().isoformat()
            for ownership in self._new_ownerships(property.id, ownership_inputs, effective_on, now):
                transaction.insert_ownership(ownership)
                transaction.record_change(
                    entity_type="property_ownership",
                    entity_id=ownership.id,
                    action="created",
                    before=None,
                    after=ownership.to_dict(),
                    reason="ownership_created",
                    correlation_id=correlation_id,
                )
            new_spaces = self._new_spaces(property.id, command, now)
            for space, space_command in zip(new_spaces, command.spaces or (), strict=True):
                transaction.insert_space(space)
                transaction.record_change(
                    entity_type="space",
                    entity_id=space.id,
                    action="created",
                    before=None,
                    after=space.to_dict(),
                    reason="space_created",
                    correlation_id=correlation_id,
                )
                self._insert_initial_statuses(
                    transaction,
                    space,
                    space_command,
                    now=now,
                    correlation_id=correlation_id,
                    effective_on=effective_on,
                )
            return property

        return self._inventory_write(
            InventoryCommand(
                "create_property",
                None,
                expected_revision,
                idempotency_key,
                {
                    **asdict(command),
                    **(
                        {"duplicateReviewToken": duplicate_review_token}
                        if duplicate_review_token is not None
                        else {}
                    ),
                },
            ),
            write,
            as_of,
            correlation_id,
        )

    def get_property(
        self,
        property_id: str,
        *,
        include_ownership_timeline: bool = False,
        include_archive_readiness: bool = False,
    ) -> dict[str, object]:
        as_of = self._instant()

        def read(transaction: PortfolioTransaction) -> dict[str, object]:
            records = transaction.property_views_for_ids([property_id])
            if not records:
                raise PortfolioNotFoundError("Property was not found.")
            property, ownerships, parties, spaces = records[0]
            periods, availability = transaction.space_statuses([item.id for item in spaces])
            result = self._with_statuses(
                self._property_view(property, ownerships, parties, spaces, as_of=as_of),
                spaces,
                periods,
                availability,
                as_of=as_of,
            )
            if include_ownership_timeline:
                result["ownershipTimeline"] = [
                    item.to_dict(parties.get(item.party_id))
                    for item in ownerships
                    if item.ends_on is None or item.ends_on > item.starts_on
                ]
            if include_archive_readiness:
                result["archiveReadiness"] = self._archive_readiness(
                    transaction, property, spaces, periods, as_of
                )
            return result

        return self.unit_of_work.read(read)

    def list_properties(self, **inputs: Unpack[ListPropertiesInputs]) -> list[dict[str, object]]:
        validate_keywords(ListPropertiesInputs, inputs)
        status = inputs.get("status", None)
        ownership_context_filter = inputs.get("ownership_context_filter", None)
        occupancy_filter = inputs.get("occupancy_filter", None)
        availability_filter = inputs.get("availability_filter", None)
        needs_attention = inputs.get("needs_attention", None)
        as_of = inputs.get("as_of", None)
        _validate_property_filters(
            status, ownership_context_filter, occupancy_filter, availability_filter
        )
        as_of = as_of or self._instant()

        def read(transaction: PortfolioTransaction) -> list[dict[str, object]]:
            raw = transaction.property_views(status=status)
            all_spaces = [space for _, _, _, spaces in raw for space in spaces]
            period_map, availability_map = transaction.space_statuses(
                [space.id for space in all_spaces]
            )
            records = [
                self._with_statuses(
                    self._property_view(property, ownerships, parties, spaces, as_of=as_of),
                    spaces,
                    period_map,
                    availability_map,
                    as_of=as_of,
                )
                for property, ownerships, parties, spaces in raw
            ]
            filtered = []
            for record in records:
                active_spaces = record["spaces"] if record["status"] == "active" else []
                active_spaces = [space for space in active_spaces if space["status"] == "active"]
                if (
                    ownership_context_filter is not None
                    and record["ownershipContext"] != ownership_context_filter
                ):
                    continue
                if occupancy_filter is not None and not any(
                    space["currentOccupancy"]["occupancyStatus"] == occupancy_filter
                    for space in active_spaces
                ):
                    continue
                if availability_filter is not None and not any(
                    space["availability"]["availabilityStatus"] == availability_filter
                    for space in active_spaces
                ):
                    continue
                if (
                    needs_attention is not None
                    and bool(record["statusSummary"]["needsAttentionCount"]) != needs_attention
                ):
                    continue
                filtered.append(record)
            return filtered

        return self.unit_of_work.read(read)

    def page_properties(self, **inputs: Unpack[PagePropertiesInputs]) -> dict[str, object]:
        validate_keywords(PagePropertiesInputs, inputs)
        status = inputs.get("status", None)
        ownership_context_filter = inputs.get("ownership_context_filter", None)
        occupancy_filter = inputs.get("occupancy_filter", None)
        availability_filter = inputs.get("availability_filter", None)
        needs_attention = inputs.get("needs_attention", None)
        page_size = inputs.get("page_size", 100)
        cursor = inputs.get("cursor", None)
        if type(page_size) is not int or not 1 <= page_size <= 500:
            raise PortfolioError("Page size must be between 1 and 500.")
        _validate_property_filters(
            status, ownership_context_filter, occupancy_filter, availability_filter
        )
        as_of = self._instant()
        marker = None if cursor is None else _property_cursor(cursor)

        def read(transaction: PortfolioTransaction) -> dict[str, object]:
            local_days = {
                zone: as_of.astimezone(ZoneInfo(zone)).date().isoformat()
                for zone in transaction.property_time_zones()
            }
            if not local_days:
                return {
                    "items": [],
                    "nextCursor": None,
                    "matchingTotal": 0,
                    "asOf": as_of.isoformat(),
                }
            ids, total = transaction.property_page_ids(
                status=status,
                ownership_context=ownership_context_filter,
                occupancy=occupancy_filter,
                availability=availability_filter,
                needs_attention=needs_attention,
                local_days=local_days,
                cursor=marker,
                limit=page_size + 1,
            )
            has_next = len(ids) > page_size
            raw = transaction.property_views_for_ids(ids[:page_size])
            all_spaces = [space for _, _, _, spaces in raw for space in spaces]
            period_map, availability_map = transaction.space_statuses(
                [space.id for space in all_spaces]
            )
            items = [
                self._with_statuses(
                    self._property_view(property, ownerships, parties, spaces, as_of=as_of),
                    spaces,
                    period_map,
                    availability_map,
                    as_of=as_of,
                )
                for property, ownerships, parties, spaces in raw
            ]
            next_cursor = None if not has_next or not items else _encode_property_cursor(items[-1])
            return {
                "items": items,
                "nextCursor": next_cursor,
                "matchingTotal": total,
                "asOf": as_of.isoformat(),
            }

        return self.unit_of_work.read(read)

    def add_space(
        self,
        property_id: str,
        command: SpaceCreateCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction) -> Space:
            property = transaction.get_property(property_id)
            if property is None:
                raise KeyError
            if property.status != "active" or property.inventory_layout != "office_suites":
                raise PortfolioError(
                    "Spaces can only be added to an active office-suites property."
                )
            normalized_name = _space_name_key(command.display_name)
            self._ensure_space_name_available(transaction, property_id, normalized_name)
            space = Space(
                id=str(uuid4()),
                property_id=property_id,
                space_kind="office_suite",
                display_name=command.display_name,
                normalized_name=normalized_name,
                suite_or_floor=command.suite_or_floor,
                notes=command.notes,
                status="active",
                created_at=now,
                updated_at=now,
                status_revision=0,
                archived_at=None,
                archived_by_property_operation_id=None,
            )
            transaction.insert_space(space)
            transaction.record_change(
                entity_type="space",
                entity_id=space.id,
                action="created",
                before=None,
                after=space.to_dict(),
                reason="space_created",
                correlation_id=correlation_id,
            )
            self._insert_initial_statuses(
                transaction,
                space,
                command,
                now=now,
                correlation_id=correlation_id,
                effective_on=as_of.astimezone(ZoneInfo(property.time_zone)).date().isoformat(),
            )
            return space

        return self._inventory_write(
            InventoryCommand(
                "add_space", property_id, expected_revision, idempotency_key, asdict(command)
            ),
            write,
            as_of,
            correlation_id,
        )

    def archive_space(
        self, space_id: str, *, confirmed: bool, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        if confirmed is not True:
            raise PortfolioError("Archiving a space requires explicit confirmation.")
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction) -> Space:
            current = transaction.get_space(space_id)
            if current is None:
                raise KeyError
            if current.status == "archived":
                return current
            property = transaction.get_property(current.property_id)
            if property is None or property.status != "active":
                raise PortfolioError("A space can only be archived under an active property.")
            active_spaces = transaction.spaces(current.property_id, active_only=True)
            if len(active_spaces) <= 1:
                raise PortfolioError("Archive the property and its last active space together.")
            self._assert_space_can_archive(
                transaction,
                current,
                self._local_day(transaction, current, as_of),
                transaction.signed_leases([current.id]).get(current.id, []),
            )
            archived = replace(
                current,
                status="archived",
                updated_at=now,
                archived_at=now,
                archived_by_property_operation_id=None,
            )
            transaction.replace_space(archived)
            transaction.record_change(
                entity_type="space",
                entity_id=space_id,
                action="status_changed",
                before=current.to_dict(),
                after=archived.to_dict(),
                reason="space_archived",
                correlation_id=correlation_id,
            )
            return archived

        return self._inventory_write(
            InventoryCommand(
                "archive_space",
                space_id,
                expected_revision,
                idempotency_key,
                {"confirmed": confirmed},
            ),
            write,
            as_of,
            correlation_id,
        )

    def patch_space(
        self,
        space_id: str,
        changes: dict[str, object],
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        allowed = {"displayName", "suiteOrFloor", "notes"}
        if not changes or set(changes) - allowed:
            raise PortfolioError("A space patch requires supported fields.")
        changes = dict(changes)
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction) -> Space:
            current = transaction.get_space(space_id)
            if current is None:
                raise KeyError
            property = transaction.get_property(current.property_id)
            if property is None or property.status != "active":
                raise PortfolioError("A space can only be edited under an active property.")
            command = SpaceUpdateCommand(
                display_name=changes.get("displayName", current.display_name),
                suite_or_floor=changes.get("suiteOrFloor", current.suite_or_floor),
                notes=changes.get("notes", current.notes),
            )
            normalized_name = _space_name_key(command.display_name)
            if current.status == "active":
                self._ensure_space_name_available(
                    transaction,
                    current.property_id,
                    normalized_name,
                    exclude_space_id=current.id,
                )
            updated = replace(
                current,
                display_name=command.display_name,
                normalized_name=normalized_name,
                suite_or_floor=command.suite_or_floor,
                notes=command.notes,
            )
            if updated == current:
                return current
            updated = replace(updated, updated_at=now)
            transaction.replace_space(updated)
            transaction.record_change(
                entity_type="space",
                entity_id=space_id,
                action="updated",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="space_updated",
                correlation_id=correlation_id,
            )
            return updated

        return self._inventory_write(
            InventoryCommand("patch_space", space_id, expected_revision, idempotency_key, changes),
            write,
            as_of,
            correlation_id,
        )

    def restore_space(
        self, space_id: str, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction) -> Space:
            current = transaction.get_space(space_id)
            if current is None:
                raise KeyError
            if current.status == "active":
                return current
            property = transaction.get_property(current.property_id)
            if property is None or property.status != "active":
                raise PortfolioError("A space cannot be restored while its property is archived.")
            if property.inventory_layout != "office_suites":
                raise PortfolioError("Whole-property spaces are restored with their property.")
            self._ensure_space_name_available(
                transaction,
                current.property_id,
                current.normalized_name,
                exclude_space_id=current.id,
            )
            restored = replace(
                current,
                status="active",
                updated_at=now,
                archived_at=None,
                archived_by_property_operation_id=None,
            )
            transaction.replace_space(restored)
            transaction.record_change(
                entity_type="space",
                entity_id=space_id,
                action="status_changed",
                before=current.to_dict(),
                after=restored.to_dict(),
                reason="space_restored",
                correlation_id=correlation_id,
            )
            return restored

        return self._inventory_write(
            InventoryCommand("restore_space", space_id, expected_revision, idempotency_key, {}),
            write,
            as_of,
            correlation_id,
        )

    def patch_property(
        self,
        property_id: str,
        changes: dict[str, object],
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        allowed = {
            "displayName",
            "timeZone",
            "addressLine1",
            "addressLine2",
            "city",
            "region",
            "postalCode",
            "countryCode",
            "notes",
        }
        if not changes or set(changes) - allowed:
            raise PortfolioError("A property patch requires supported fields.")
        changes = dict(changes)
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction) -> Property:
            current = transaction.get_property(property_id)
            if current is None:
                raise KeyError
            values = {
                "display_name": changes.get("displayName", current.display_name),
                "address_line_1": changes.get("addressLine1", current.address_line_1),
                "address_line_2": changes.get("addressLine2", current.address_line_2),
                "city": changes.get("city", current.city),
                "region": changes.get("region", current.region),
                "postal_code": changes.get("postalCode", current.postal_code),
                "country_code": changes.get("countryCode", current.country_code),
                "notes": changes.get("notes", current.notes),
            }
            command = PropertyUpdateCommand(**values)
            if "postalCode" in changes or "countryCode" in changes:
                _validate_us_postal_code(command.country_code, command.postal_code)
            time_zone = current.time_zone
            if changes.get("timeZone") is not None:
                try:
                    ZoneInfo(changes["timeZone"])
                except (ValueError, KeyError, TypeError) as error:
                    raise PortfolioError("Choose a valid IANA time zone.") from error
                time_zone = changes["timeZone"]
            elif "timeZone" in changes or address_time_zone_changed(
                asdict(current), asdict(command)
            ):
                time_zone = self._time_zone_for(command)
            updated = replace(
                current,
                display_name=command.display_name,
                address_line_1=command.address_line_1,
                address_line_2=command.address_line_2,
                city=command.city,
                region=command.region,
                postal_code=command.postal_code,
                country_code=command.country_code,
                time_zone=time_zone,
                notes=command.notes,
            )
            if updated == current:
                return current
            updated = replace(updated, updated_at=now)
            transaction.replace_property(updated)
            transaction.record_change(
                entity_type="property",
                entity_id=updated.id,
                action="updated",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="property_updated",
                correlation_id=correlation_id,
            )
            return updated

        return self._inventory_write(
            InventoryCommand(
                "patch_property", property_id, expected_revision, idempotency_key, changes
            ),
            write,
            as_of,
            correlation_id,
        )

    def _time_zone_for(self, command: PropertyCreateCommand | PropertyUpdateCommand) -> str:
        override = getattr(command, "time_zone", None)
        if override:
            try:
                ZoneInfo(override)
            except (ValueError, KeyError) as error:
                raise PortfolioError("Choose a valid IANA time zone.") from error
            return override
        return self.time_zone_resolver.resolve(
            address_line_1=command.address_line_1,
            city=command.city,
            region=command.region,
            postal_code=command.postal_code,
            country_code=command.country_code,
        )

    def _instant(self) -> datetime:
        instant = self._clock()
        if (
            not isinstance(instant, datetime)
            or instant.tzinfo is None
            or instant.utcoffset() is None
        ):
            raise PortfolioError("Portfolio clock must return an aware timestamp.")
        return instant.astimezone(UTC)

    @staticmethod
    def _local_day(transaction: PortfolioTransaction, space: Space, as_of: datetime) -> str:
        property = transaction.get_property(space.property_id)
        if property is None:
            raise PortfolioError("Space property is missing.")
        return as_of.astimezone(ZoneInfo(property.time_zone)).date().isoformat()

    @staticmethod
    def _supersede_period(
        transaction: PortfolioTransaction,
        superseded: SpaceOccupancyPeriod,
        replacement: SpaceOccupancyPeriod,
    ) -> None:
        # Stage the replacement outside the valid timeline so the self-reference
        # and single-open-period constraints are true at every write.
        transaction.insert_occupancy_period(replace(replacement, record_state="superseded"))
        transaction.replace_occupancy_period(superseded)
        transaction.replace_occupancy_period(replacement)

    def _prepare_status_mutation(
        self,
        transaction: PortfolioTransaction,
        space: Space,
        **inputs: Unpack[PrepareStatusMutationInputs],
    ) -> tuple[str, dict[str, object] | None]:
        validate_keywords(PrepareStatusMutationInputs, inputs)
        expected_revision = inputs["expected_revision"]
        idempotency_key = inputs["idempotency_key"]
        payload = inputs["payload"]
        as_of = inputs["as_of"]
        if type(expected_revision) is not int or expected_revision < 0:
            raise PortfolioError("Expected revision must be a non-negative integer.")
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise PortfolioError("An idempotency key is required.")
        fingerprint = dumps(
            {**payload, "expectedRevision": expected_revision},
            sort_keys=True,
            separators=(",", ":"),
        )
        existing = transaction.status_operation(idempotency_key)
        if existing is not None:
            if existing["space_id"] != space.id:
                raise PortfolioConflictError(
                    "This idempotency key was already used for another space.",
                    code="portfolio_status_payload_conflict",
                )
            if existing["request_fingerprint"] != fingerprint:
                raise PortfolioConflictError(
                    "This idempotency key was already used with a different request.",
                    code="portfolio_status_payload_conflict",
                )
            return fingerprint, loads(str(existing["result_snapshot"]))
        if space.status_revision != expected_revision:
            effective_on = self._local_day(transaction, space, as_of)
            snapshot = self._temporal_status(
                self._space_status_view(
                    space,
                    transaction.occupancy_periods(space.id),
                    transaction.availability(space.id),
                    effective_on=effective_on,
                ),
                as_of,
                effective_on,
            )
            raise PortfolioConflictError(
                f"Status revision is stale; current revision is {space.status_revision}.",
                current_status=snapshot,
                code="portfolio_status_revision_conflict",
            )
        if space.status != "active":
            raise PortfolioConflictError(
                "Manual status changes require an active space.",
                code="portfolio_status_lifecycle_conflict",
            )
        return fingerprint, None

    def get_status_operation(
        self,
        *,
        operation_id: str | None = None,
        space_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, object]:
        """Return the retained manual command receipt, never recompute its result."""

        def read(transaction: PortfolioTransaction):
            operation = (
                transaction.status_operation_by_id(operation_id)
                if operation_id is not None
                else transaction.status_operation(str(idempotency_key))
            )
            if operation is None or (space_id is not None and operation["space_id"] != space_id):
                raise PortfolioNotFoundError("Status operation was not found.")
            snapshot = loads(str(operation["result_snapshot"]))
            if "currentOccupancy" not in snapshot:
                raise PortfolioNotFoundError("Manual status operation was not found.")
            return {
                "operationId": operation["id"],
                "spaceId": operation["space_id"],
                "idempotencyKey": operation["idempotency_key"],
                "revision": operation["result_revision"],
                "committedAt": operation["created_at"],
                "result": snapshot,
            }

        return self.unit_of_work.read(read)

    def _manual_status_write(self, space_id: str, as_of: datetime, operation):
        def write(transaction: PortfolioTransaction):
            try:
                return operation(transaction)
            except PortfolioConflictError as error:
                space = transaction.get_space(space_id)
                if space is not None and error.current_status is None:
                    property = transaction.get_property(space.property_id)
                    if property is not None:
                        error.current_status = space_status_snapshot(
                            space,
                            property,
                            transaction.occupancy_periods(space_id),
                            transaction.availability(space_id),
                            as_of,
                        )
                if error.code == "portfolio_conflict":
                    error.code = "portfolio_status_lifecycle_conflict"
                raise

        return self._not_found_from_key_error(write, label="Space")

    @staticmethod
    def _status_mutation_finish(
        transaction: PortfolioTransaction,
        space: Space,
        **inputs: Unpack[StatusMutationFinishInputs],
    ) -> dict[str, object]:
        validate_keywords(StatusMutationFinishInputs, inputs)
        now = inputs["now"]
        idempotency_key = inputs["idempotency_key"]
        fingerprint = inputs["fingerprint"]
        result = inputs["result"]
        revised = replace(space, status_revision=space.status_revision + 1, updated_at=now)
        transaction.replace_space(revised)
        result = {
            **result,
            "updatedAt": revised.updated_at,
            "revision": revised.status_revision,
            "operationId": str(uuid4()),
        }
        transaction.insert_status_operation(
            {
                "id": result["operationId"],
                "space_id": space.id,
                "idempotency_key": idempotency_key,
                "request_fingerprint": fingerprint,
                "result_revision": revised.status_revision,
                "result_snapshot": dumps(result, sort_keys=True, separators=(",", ":")),
                "created_at": now,
            }
        )
        return result

    @staticmethod
    def _temporal_status(
        result: dict[str, object], as_of: datetime, effective_on: str
    ) -> dict[str, object]:
        return {**result, "asOf": as_of.isoformat(), "effectiveLocalDate": effective_on}

    def _finish_manual_status(
        self,
        transaction: PortfolioTransaction,
        space: Space,
        **inputs: Unpack[FinishManualStatusInputs],
    ) -> dict[str, object]:
        validate_keywords(FinishManualStatusInputs, inputs)
        as_of = inputs["as_of"]
        today = inputs["today"]
        idempotency_key = inputs["idempotency_key"]
        fingerprint = inputs["fingerprint"]
        availability = inputs.get("availability", None)
        result = self._temporal_status(
            self._space_status_view(
                space,
                transaction.occupancy_periods(space.id),
                transaction.availability(space.id) if availability is None else availability,
                effective_on=today,
            ),
            as_of,
            today,
        )
        return self._status_mutation_finish(
            transaction,
            space,
            now=as_of.isoformat(),
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            result=result,
        )

    def archive_property(
        self, property_id: str, *, confirmed: bool, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        if confirmed is not True:
            raise PortfolioError("Archiving a property requires explicit confirmation.")
        return self._change_property_status(
            property_id, "archived", expected_revision, idempotency_key, {"confirmed": confirmed}
        )

    def restore_property(
        self, property_id: str, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        return self._change_property_status(
            property_id, "active", expected_revision, idempotency_key, {}
        )

    def _change_property_status(
        self,
        property_id: str,
        status: str,
        expected_revision: int,
        idempotency_key: str,
        payload: dict[str, object],
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction) -> Property:
            current = transaction.get_property(property_id)
            if current is None:
                raise KeyError
            today = as_of.astimezone(ZoneInfo(current.time_zone)).date().isoformat()
            if current.status == status:
                return current
            if status == "archived":
                conflicts = transaction.property_archive_conflicts(property_id)
                if conflicts:
                    raise PortfolioError(conflicts[0])
            if status == "active" and not transaction.ownerships_at(property_id, today):
                raise PortfolioError(
                    "An active property requires an active ownership relationship."
                )
            updated = replace(
                current,
                status=status,
                updated_at=now,
                archived_at=now if status == "archived" else None,
            )
            transaction.replace_property(updated)
            if status == "archived":
                self._archive_property_spaces(transaction, property_id, today, now, correlation_id)
            if status == "active":
                self._restore_property_spaces(transaction, property_id, now, correlation_id)
            transaction.record_change(
                entity_type="property",
                entity_id=updated.id,
                action="status_changed",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="property_status_changed",
                correlation_id=correlation_id,
            )
            return updated

        return self._inventory_write(
            InventoryCommand(
                "archive_property" if status == "archived" else "restore_property",
                property_id,
                expected_revision,
                idempotency_key,
                payload,
            ),
            write,
            as_of,
            correlation_id,
        )

    def archive_party(self, party_id: str, *, confirmed: bool) -> Party:
        if confirmed is not True:
            raise PortfolioError("Archiving a party requires explicit confirmation.")
        correlation_id, now = str(uuid4()), _now()

        def write(transaction: PortfolioTransaction) -> Party:
            current = transaction.get_party(party_id)
            if current is None:
                raise KeyError
            if current.archived_at is not None:
                return current
            if transaction.open_ownerships_for_party(party_id):
                raise PortfolioError(
                    "A party with a current or scheduled property ownership cannot be archived."
                )
            if conflicts := transaction.party_role_conflicts(party_id):
                raise PortfolioConflictError(conflicts[0])
            updated = replace(current, updated_at=now, archived_at=now)
            transaction.replace_party(updated)
            transaction.record_change(
                entity_type="party",
                entity_id=party_id,
                action="status_changed",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="party_archived",
                correlation_id=correlation_id,
            )
            return updated

        return self._not_found_from_key_error(write, label="Party")

    def restore_party(self, party_id: str) -> Party:
        correlation_id, now = str(uuid4()), _now()

        def write(transaction: PortfolioTransaction) -> Party:
            current = transaction.get_party(party_id)
            if current is None:
                raise KeyError
            if current.archived_at is None:
                return current
            updated = replace(current, updated_at=now, archived_at=None)
            transaction.replace_party(updated)
            transaction.record_change(
                entity_type="party",
                entity_id=party_id,
                action="status_changed",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="party_restored",
                correlation_id=correlation_id,
            )
            return updated

        return self._not_found_from_key_error(write, label="Party")

    def replace_ownerships(
        self,
        property_id: str,
        ownerships: tuple[OwnershipInput, ...],
        effective_on: str,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[ReplaceOwnershipsInputs],
    ) -> dict[str, object]:
        validate_keywords(ReplaceOwnershipsInputs, inputs)
        schedule_from = inputs.get("schedule_from", None)
        schedule_action = inputs.get("schedule_action", None)
        confirmed = inputs.get("confirmed", None)
        _validate_ownerships(ownerships)
        effective = _date(effective_on)
        if schedule_from is not None or schedule_action is not None or confirmed is not None:
            if (
                schedule_action not in {"reschedule", "cancel"}
                or not schedule_from
                or confirmed is not True
            ):
                raise PortfolioError("Confirm the scheduled ownership change before saving.")
            schedule_from = _date(schedule_from)
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction) -> list[PropertyOwnership]:
            property = transaction.get_property(property_id)
            if property is None:
                raise KeyError
            today = as_of.astimezone(ZoneInfo(property.time_zone)).date().isoformat()
            if property.status != "active":
                raise PortfolioError("Ownership can only be changed for an active property.")
            if schedule_action and schedule_from:
                return self._edit_scheduled_ownership(
                    transaction,
                    property_id,
                    scheduled=schedule_from,
                    effective=effective,
                    today=today,
                    action=schedule_action,
                    now=now,
                    correlation_id=correlation_id,
                )
            extending_initial, future = _extending_initial_ownership(
                transaction, property_id, effective, today
            )
            resolved_inputs = self._resolve_ownership_inputs(
                transaction, ownerships, correlation_id, now
            )
            existing = (
                future if extending_initial else transaction.ownerships_at(property_id, effective)
            )
            if (
                not extending_initial
                and effective > today
                and any(item.starts_on == effective for item in existing)
            ):
                raise PortfolioError(
                    "Ownership changes cannot replace an existing change on the same date."
                )
            prior_snapshot = [item.to_dict() for item in existing]
            if not extending_initial and sorted(
                (item.owner_kind, item.party_id or "", item.share_basis_points) for item in existing
            ) == sorted(
                (item.owner_kind, item.party_id or "", item.share_basis_points)
                for item in resolved_inputs
            ):
                return existing
            _end_ownerships(
                transaction, existing, extending_initial, effective, (now, correlation_id)
            )
            created = self._new_ownerships(property_id, resolved_inputs, effective, now)
            for item in created:
                transaction.insert_ownership(item)
                transaction.record_change(
                    entity_type="property_ownership",
                    entity_id=item.id,
                    action="created",
                    before=None,
                    after=item.to_dict(),
                    reason="ownership_replaced",
                    correlation_id=correlation_id,
                )
            transaction.record_change(
                entity_type="property",
                entity_id=property_id,
                action="ownership_changed",
                before={
                    "ownerships": prior_snapshot,
                    "ownershipContext": ownership_context(existing),
                },
                after={
                    "effectiveOn": effective,
                    "ownerships": [item.to_dict() for item in created],
                    "ownershipContext": ownership_context(created),
                },
                reason="ownership_replaced",
                correlation_id=correlation_id,
            )
            return created

        return self._inventory_write(
            InventoryCommand(
                "replace_ownerships",
                property_id,
                expected_revision,
                idempotency_key,
                {
                    "ownerships": [asdict(item) for item in ownerships],
                    "effectiveOn": effective,
                    **(
                        {
                            "scheduledFrom": schedule_from,
                            "scheduleAction": schedule_action,
                            "confirmed": True,
                        }
                        if schedule_action
                        else {}
                    ),
                },
            ),
            write,
            as_of,
            correlation_id,
        )

    def _edit_scheduled_ownership(
        self, transaction, property_id, **inputs: Unpack[EditScheduledOwnershipInputs]
    ) -> list[PropertyOwnership]:
        validate_keywords(EditScheduledOwnershipInputs, inputs)
        scheduled = inputs["scheduled"]
        effective = inputs["effective"]
        today = inputs["today"]
        action = inputs["action"]
        now = inputs["now"]
        correlation_id = inputs["correlation_id"]
        if scheduled <= today:
            raise PortfolioError("Only future ownership changes can be rescheduled or cancelled.")
        periods = [
            row
            for row in transaction.all_ownerships(property_id)
            if row.ends_on is None or row.ends_on > row.starts_on
        ]
        selected = [row for row in periods if row.starts_on == scheduled]
        previous = [row for row in periods if row.ends_on == scheduled]
        if not selected or not previous:
            raise PortfolioError("This scheduled ownership change is no longer available.")
        following = selected[0].ends_on
        if action == "reschedule" and (
            effective <= today
            or effective <= max(row.starts_on for row in previous)
            or (following is not None and effective >= following)
        ):
            raise PortfolioError("Choose a future date between the neighboring ownership changes.")
        if action == "reschedule" and effective == scheduled:
            return selected

        reason = (
            "ownership_schedule_cancelled"
            if action == "cancel"
            else "ownership_schedule_rescheduled"
        )

        def change(row, updated):
            transaction.end_ownership(updated)
            transaction.record_change(
                entity_type="property_ownership",
                entity_id=row.id,
                action="updated",
                before=row.to_dict(),
                after=updated.to_dict(),
                reason=reason,
                correlation_id=correlation_id,
            )

        for row in selected:
            change(row, replace(row, ends_on=scheduled, ended_at=now))
        previous_end = following if action == "cancel" else effective
        for row in previous:
            change(row, replace(row, ends_on=previous_end, ended_at=now if previous_end else None))
        result = []
        if action == "reschedule":
            for row in selected:
                added = replace(
                    row,
                    id=str(uuid4()),
                    starts_on=effective,
                    created_at=now,
                )
                transaction.insert_ownership(added)
                transaction.record_change(
                    entity_type="property_ownership",
                    entity_id=added.id,
                    action="created",
                    before=None,
                    after=added.to_dict(),
                    reason=reason,
                    correlation_id=correlation_id,
                )
                result.append(added)
        return result or [
            replace(row, ends_on=previous_end, ended_at=now if previous_end else None)
            for row in previous
        ]

    def list_parties(
        self, *, active_only: bool = False, search: str | None = None
    ) -> list[dict[str, object]]:
        if self.party_reads is not None:
            parties = self.party_reads.search(
                active_only=active_only, search=_optional(search, "Search", 240)
            )
            methods_by_party = self.party_reads.methods_for_parties([party.id for party in parties])
            return [
                {
                    **party.to_dict(),
                    "contactMethods": [
                        {
                            "id": method.id,
                            "methodKind": method.method_kind,
                            "displayValue": method.display_value,
                            "extension": method.extension,
                            "label": method.label,
                        }
                        for method in methods_by_party.get(party.id, [])
                        if method.status == "active"
                    ],
                }
                for party in parties
            ]
        if search is not None:
            raise PortfolioError("Party search is unavailable without a party read adapter.")
        return [
            {**party.to_dict(), "contactMethods": []}
            for party in self.unit_of_work.parties(active_only=active_only)
        ]

    def get_space_status(self, space_id: str) -> dict[str, object]:
        space = self.unit_of_work.get_space(space_id)
        if space is None:
            raise PortfolioNotFoundError("Space was not found.")
        periods_by_space, availability_by_space = self.unit_of_work.space_statuses([space_id])
        periods, availability = (
            periods_by_space.get(space_id, []),
            availability_by_space.get(space_id),
        )
        property = self.unit_of_work.get_property(space.property_id)
        if property is None:
            raise PortfolioNotFoundError("Property was not found.")
        as_of = self._instant()
        return space_status_snapshot(space, property, periods, availability, as_of)

    def portfolio_status_summary(self, property_id: str | None = None) -> dict[str, object]:
        as_of = self._instant()

        def read(transaction: PortfolioTransaction):
            if property_id is not None and transaction.get_property(property_id) is None:
                raise PortfolioNotFoundError("Property was not found.")
            return transaction.status_summary(as_of, property_id)

        counts = self.unit_of_work.read(read)
        names = {
            "activePropertyCount": "active_property_count",
            "activeSpaceCount": "active_space_count",
            "occupiedCount": "occupied_count",
            "vacantCount": "vacant_count",
            "unknownOccupancyCount": "unknown_occupancy_count",
            "availableNowCount": "available_now_count",
            "availableLaterCount": "available_later_count",
            "notAvailableCount": "not_available_count",
            "unknownAvailabilityCount": "unknown_availability_count",
            "nearestAvailableOn": "nearest_available_on",
            "needsAttentionSpaceCount": "needs_attention_space_count",
            "needsAttentionPropertyCount": "needs_attention_property_count",
        }
        return {**{name: counts[key] for name, key in names.items()}, "asOf": as_of.isoformat()}

    def change_occupancy(
        self,
        space_id: str,
        command: OccupancyCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction):
            space = transaction.get_space(space_id)
            if space is None:
                raise KeyError
            fingerprint, replay = self._prepare_status_mutation(
                transaction,
                space,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                payload={"action": "occupancy_changed", "command": repr(command)},
                as_of=as_of,
            )
            if replay is not None:
                return replay
            today = self._local_day(transaction, space, as_of)
            if command.effective_on < today:
                raise PortfolioError("Occupancy changes cannot take effect in the past.")
            if space.status != "active":
                raise PortfolioError("Occupancy can only change for an active space.")
            active = _manual_occupancy_for_change(transaction, space_id, command)
            ended = replace(active, ends_on=command.effective_on, ended_at=now)
            period = SpaceOccupancyPeriod(
                str(uuid4()),
                space_id,
                command.occupancy_status,
                command.effective_on,
                None,
                "valid",
                None,
                "manual",
                None,
                command.note,
                now,
                None,
                None,
            )
            transaction.replace_occupancy_period(ended)
            transaction.insert_occupancy_period(period)
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=active.id,
                action="ended",
                before=active.to_dict(),
                after=ended.to_dict(),
                reason="occupancy_changed",
                correlation_id=correlation_id,
            )
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=period.id,
                action="created",
                before=None,
                after=period.to_dict(),
                reason="occupancy_changed",
                correlation_id=correlation_id,
            )
            return self._finish_manual_status(
                transaction,
                space,
                as_of=as_of,
                today=today,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
            )

        return self._manual_status_write(space_id, as_of, write)

    def cancel_scheduled_occupancy(
        self, space_id: str, period_id: str, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction):
            space = transaction.get_space(space_id)
            if space is None:
                raise KeyError
            fingerprint, replay = self._prepare_status_mutation(
                transaction,
                space,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                payload={"action": "occupancy_cancelled", "periodId": period_id},
                as_of=as_of,
            )
            if replay is not None:
                return replay
            today = self._local_day(transaction, space, as_of)
            periods = transaction.occupancy_periods(space_id)
            period = next((item for item in periods if item.id == period_id), None)
            if period is None:
                raise KeyError
            if period.source_kind != "manual":
                raise PortfolioConflictError(
                    "Source-owned occupancy transitions must be changed by their owning module."
                )
            if period.record_state != "valid" or period.starts_on <= today:
                raise PortfolioError("Only a future manual occupancy transition can be cancelled.")
            future = [
                item for item in periods if item.record_state == "valid" and item.starts_on > today
            ]
            if period.id != max(future, key=lambda item: item.starts_on).id:
                raise PortfolioError(
                    "Only the latest scheduled occupancy transition can be cancelled."
                )
            previous = next(
                (
                    item
                    for item in periods
                    if item.record_state == "valid" and item.ends_on == period.starts_on
                ),
                None,
            )
            cancelled = replace(period, record_state="cancelled", cancelled_at=now)
            transaction.replace_occupancy_period(cancelled)
            if previous is not None:
                reopened = replace(previous, ends_on=None, ended_at=None)
                transaction.replace_occupancy_period(reopened)
                transaction.record_change(
                    entity_type="space_occupancy",
                    entity_id=reopened.id,
                    action="reopened",
                    before=previous.to_dict(),
                    after=reopened.to_dict(),
                    reason="occupancy_scheduled_cancelled",
                    correlation_id=correlation_id,
                )
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=period.id,
                action="cancelled",
                before=period.to_dict(),
                after=cancelled.to_dict(),
                reason="occupancy_scheduled_cancelled",
                correlation_id=correlation_id,
            )
            return self._finish_manual_status(
                transaction,
                space,
                as_of=as_of,
                today=today,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
            )

        return self._manual_status_write(space_id, as_of, write)

    def replace_scheduled_occupancy(
        self,
        space_id: str,
        period_id: str,
        command: OccupancyCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction):
            space = transaction.get_space(space_id)
            if space is None:
                raise KeyError
            fingerprint, replay = self._prepare_status_mutation(
                transaction,
                space,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                payload={
                    "action": "occupancy_replaced",
                    "periodId": period_id,
                    "command": repr(command),
                },
                as_of=as_of,
            )
            if replay is not None:
                return replay
            today = self._local_day(transaction, space, as_of)
            periods = transaction.occupancy_periods(space_id)
            period = next((item for item in periods if item.id == period_id), None)
            if period is None:
                raise KeyError
            future = [
                item for item in periods if item.record_state == "valid" and item.starts_on > today
            ]
            if period.source_kind != "manual":
                raise PortfolioConflictError(
                    "Source-owned occupancy transitions must be changed by their owning module."
                )
            if (
                period.record_state != "valid"
                or not future
                or period.id != max(future, key=lambda item: item.starts_on).id
            ):
                raise PortfolioError("Only the latest future manual transition can be replaced.")
            if command.effective_on != period.starts_on:
                raise PortfolioError("A replacement must keep the scheduled effective date.")
            replacement = SpaceOccupancyPeriod(
                id=str(uuid4()),
                space_id=space_id,
                occupancy_status=command.occupancy_status,
                starts_on=period.starts_on,
                ends_on=period.ends_on,
                record_state="valid",
                superseded_by_id=None,
                source_kind="manual",
                source_id=None,
                note=command.note,
                created_at=now,
                ended_at=None,
                cancelled_at=None,
            )
            superseded = replace(
                period,
                record_state="superseded",
                superseded_by_id=replacement.id,
            )
            self._supersede_period(transaction, superseded, replacement)
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=period.id,
                action="superseded",
                before=period.to_dict(),
                after=superseded.to_dict(),
                reason="occupancy_scheduled_replaced",
                correlation_id=correlation_id,
            )
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=replacement.id,
                action="created",
                before=None,
                after=replacement.to_dict(),
                reason="occupancy_scheduled_replaced",
                correlation_id=correlation_id,
            )
            return self._finish_manual_status(
                transaction,
                space,
                as_of=as_of,
                today=today,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
            )

        return self._manual_status_write(space_id, as_of, write)

    def correct_occupancy(
        self,
        space_id: str,
        period_id: str,
        command: OccupancyCorrectionCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction):
            space = transaction.get_space(space_id)
            if space is None:
                raise KeyError
            fingerprint, replay = self._prepare_status_mutation(
                transaction,
                space,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                payload={
                    "action": "occupancy_corrected",
                    "periodId": period_id,
                    "command": repr(command),
                },
                as_of=as_of,
            )
            if replay is not None:
                return replay
            periods = transaction.occupancy_periods(space_id)
            period = next((item for item in periods if item.id == period_id), None)
            if period is None:
                raise KeyError
            today = self._local_day(transaction, space, as_of)
            if (
                period.source_kind != "manual"
                or period.record_state != "valid"
                or not (
                    period.starts_on <= today and (period.ends_on is None or period.ends_on > today)
                )
            ):
                raise PortfolioConflictError(
                    "Only a current manual occupancy transition can be corrected."
                )
            if command.occupancy.effective_on != period.starts_on:
                raise PortfolioError("A correction must keep the original effective date.")
            replacement = SpaceOccupancyPeriod(
                id=str(uuid4()),
                space_id=space_id,
                occupancy_status=command.occupancy.occupancy_status,
                starts_on=period.starts_on,
                ends_on=period.ends_on,
                record_state="valid",
                superseded_by_id=None,
                source_kind="manual",
                source_id=None,
                note=command.occupancy.note,
                created_at=now,
                ended_at=period.ended_at,
                cancelled_at=None,
            )
            superseded = replace(period, record_state="superseded", superseded_by_id=replacement.id)
            self._supersede_period(transaction, superseded, replacement)
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=period.id,
                action="superseded",
                before=period.to_dict(),
                after=superseded.to_dict(),
                reason=command.reason,
                correlation_id=correlation_id,
            )
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=replacement.id,
                action="created",
                before=None,
                after=replacement.to_dict(),
                reason=command.reason,
                correlation_id=correlation_id,
            )
            return self._finish_manual_status(
                transaction,
                space,
                as_of=as_of,
                today=today,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
            )

        return self._manual_status_write(space_id, as_of, write)

    def reschedule_scheduled_occupancy(
        self,
        space_id: str,
        period_id: str,
        command: OccupancyCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction):
            space = transaction.get_space(space_id)
            if space is None:
                raise KeyError
            fingerprint, replay = self._prepare_status_mutation(
                transaction,
                space,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                payload={
                    "action": "occupancy_rescheduled",
                    "periodId": period_id,
                    "command": repr(command),
                },
                as_of=as_of,
            )
            if replay is not None:
                return replay
            periods = transaction.occupancy_periods(space_id)
            period = next((item for item in periods if item.id == period_id), None)
            if period is None:
                raise KeyError
            today = self._local_day(transaction, space, as_of)
            previous = _previous_scheduled_period(periods, period, command, today)
            replacement = SpaceOccupancyPeriod(
                id=str(uuid4()),
                space_id=space_id,
                occupancy_status=command.occupancy_status,
                starts_on=command.effective_on,
                ends_on=period.ends_on,
                record_state="valid",
                superseded_by_id=None,
                source_kind="manual",
                source_id=None,
                note=command.note,
                created_at=now,
                ended_at=None,
                cancelled_at=None,
            )
            superseded = replace(period, record_state="superseded", superseded_by_id=replacement.id)
            adjusted_previous = replace(previous, ends_on=command.effective_on, ended_at=now)
            transaction.replace_occupancy_period(adjusted_previous)
            self._supersede_period(transaction, superseded, replacement)
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=previous.id,
                action="ended",
                before=previous.to_dict(),
                after=adjusted_previous.to_dict(),
                reason="occupancy_scheduled_rescheduled",
                correlation_id=correlation_id,
            )
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=period.id,
                action="superseded",
                before=period.to_dict(),
                after=superseded.to_dict(),
                reason="occupancy_scheduled_rescheduled",
                correlation_id=correlation_id,
            )
            transaction.record_change(
                entity_type="space_occupancy",
                entity_id=replacement.id,
                action="created",
                before=None,
                after=replacement.to_dict(),
                reason="occupancy_scheduled_rescheduled",
                correlation_id=correlation_id,
            )
            return self._finish_manual_status(
                transaction,
                space,
                as_of=as_of,
                today=today,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
            )

        return self._manual_status_write(space_id, as_of, write)

    def change_availability(
        self,
        space_id: str,
        command: AvailabilityCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction):
            space = transaction.get_space(space_id)
            if space is None:
                raise KeyError
            fingerprint, replay = self._prepare_status_mutation(
                transaction,
                space,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                payload={"action": "availability_changed", "command": repr(command)},
                as_of=as_of,
            )
            if replay is not None:
                return replay
            today = self._local_day(transaction, space, as_of)
            if space.status != "active":
                raise PortfolioError("Availability can only change for an active space.")
            current = transaction.availability(space_id)
            if current is None:
                raise PortfolioError("Space availability is missing.")
            if current.source_kind != "manual":
                raise PortfolioConflictError(
                    "Source-owned availability must be changed by its owning module."
                )
            if (
                command.available_on is not None
                and command.available_on < today
                and command.available_on != current.available_on
            ):
                raise PortfolioError(_PAST_AVAILABILITY_DATE)
            updated = SpaceAvailability(
                space_id,
                command.availability_status,
                command.available_on,
                "manual",
                None,
                command.note,
                now,
            )
            transaction.replace_availability(updated)
            transaction.record_change(
                entity_type="space_availability",
                entity_id=space_id,
                action="updated",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="availability_changed",
                correlation_id=correlation_id,
            )
            return self._finish_manual_status(
                transaction,
                space,
                as_of=as_of,
                today=today,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                availability=updated,
            )

        return self._manual_status_write(space_id, as_of, write)

    def classify_space(
        self,
        space_id: str,
        command: SpaceClassificationCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation_id, as_of = str(uuid4()), self._instant()
        now = as_of.isoformat()

        def write(transaction: PortfolioTransaction):
            space = transaction.get_space(space_id)
            if space is None:
                raise KeyError
            fingerprint, replay = self._prepare_status_mutation(
                transaction,
                space,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                payload={"action": "space_classified", "command": repr(command)},
                as_of=as_of,
            )
            if replay is not None:
                return replay
            today = self._local_day(transaction, space, as_of)
            if command.occupancy is not None and command.occupancy.effective_on != today:
                raise PortfolioError("Initial classification takes effect today.")
            if (
                command.availability is not None
                and command.availability.available_on is not None
                and command.availability.available_on < today
            ):
                raise PortfolioError(_PAST_AVAILABILITY_DATE)
            if space.status != "active":
                raise PortfolioError("Only an active space can be classified.")
            periods = transaction.occupancy_periods(space_id)
            current = next(
                (
                    item
                    for item in periods
                    if item.record_state == "valid"
                    and item.starts_on <= today
                    and (item.ends_on is None or item.ends_on > today)
                ),
                None,
            )
            availability = transaction.availability(space_id)
            _validate_classification(current, availability, command)
            updated_availability = availability
            if command.occupancy is not None:
                if current.starts_on == today:
                    updated_period = replace(
                        current,
                        occupancy_status=command.occupancy.occupancy_status,
                        note=command.occupancy.note,
                    )
                    transaction.replace_occupancy_period(updated_period)
                    transaction.record_change(
                        entity_type="space_occupancy",
                        entity_id=updated_period.id,
                        action="classified",
                        before=current.to_dict(),
                        after=updated_period.to_dict(),
                        reason="space_initially_classified",
                        correlation_id=correlation_id,
                    )
                else:
                    ended = replace(current, ends_on=today, ended_at=now)
                    updated_period = SpaceOccupancyPeriod(
                        id=str(uuid4()),
                        space_id=space_id,
                        occupancy_status=command.occupancy.occupancy_status,
                        starts_on=today,
                        ends_on=current.ends_on,
                        record_state="valid",
                        superseded_by_id=None,
                        source_kind="manual",
                        source_id=None,
                        note=command.occupancy.note,
                        created_at=now,
                        ended_at=None,
                        cancelled_at=None,
                    )
                    transaction.replace_occupancy_period(ended)
                    transaction.insert_occupancy_period(updated_period)
                    transaction.record_change(
                        entity_type="space_occupancy",
                        entity_id=current.id,
                        action="ended",
                        before=current.to_dict(),
                        after=ended.to_dict(),
                        reason="space_initially_classified",
                        correlation_id=correlation_id,
                    )
                    transaction.record_change(
                        entity_type="space_occupancy",
                        entity_id=updated_period.id,
                        action="classified",
                        before=None,
                        after=updated_period.to_dict(),
                        reason="space_initially_classified",
                        correlation_id=correlation_id,
                    )
            if command.availability is not None:
                updated_availability = SpaceAvailability(
                    space_id=space_id,
                    availability_status=command.availability.availability_status,
                    available_on=command.availability.available_on,
                    source_kind="manual",
                    source_id=None,
                    note=command.availability.note,
                    updated_at=now,
                )
                transaction.replace_availability(updated_availability)
                transaction.record_change(
                    entity_type="space_availability",
                    entity_id=space_id,
                    action="classified",
                    before=availability.to_dict(),
                    after=updated_availability.to_dict(),
                    reason="space_initially_classified",
                    correlation_id=correlation_id,
                )
            return self._finish_manual_status(
                transaction,
                space,
                as_of=as_of,
                today=today,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                availability=updated_availability,
            )

        return self._manual_status_write(space_id, as_of, write)

    def _not_found_from_key_error(self, operation, *, label: str = "Property"):
        try:
            return self.unit_of_work.write(operation)
        except KeyError as error:
            raise PortfolioNotFoundError(f"{label} was not found.") from error

    def _inventory_view(
        self, transaction: PortfolioTransaction, raw: PropertyView, as_of: datetime
    ) -> dict[str, object]:
        property, ownerships, parties, spaces = raw
        periods, availability = transaction.space_statuses([item.id for item in spaces])
        return self._with_statuses(
            self._property_view(property, ownerships, parties, spaces, as_of=as_of),
            spaces,
            periods,
            availability,
            as_of=as_of,
        )

    def _inventory_write(
        self,
        command: InventoryCommand,
        operation: Callable[[PortfolioTransaction], Property | Space | list[PropertyOwnership]],
        as_of: datetime,
        correlation_id: str,
    ) -> dict[str, object]:
        if type(command.expected_revision) is not int or command.expected_revision < 0:
            raise PortfolioError("Expected Property revision must be a non-negative integer.")
        if (
            not isinstance(command.idempotency_key, str)
            or command.idempotency_key != command.idempotency_key.strip()
            or not 1 <= len(command.idempotency_key) <= 200
        ):
            raise PortfolioError("Idempotency key must contain 1–200 nonblank characters.")
        if command.action == "create_property" and command.expected_revision != 0:
            raise PortfolioError("Property creation requires revision zero.")
        request = command.request_json()
        request_hash = fingerprint(request)
        now = as_of.isoformat()

        def write(tx):
            retained = tx.inventory_operation(idempotency_key=command.idempotency_key)
            if retained is not None:
                _validate_inventory_replay(retained, request_hash, request)
                return loads(retained["response_json"])
            before = self._inventory_target(tx, command, as_of)
            spec = INVENTORY_COMMAND_SPECS[command.action]
            scope = SpecAuditScope(
                spec=spec,
                correlation_id=correlation_id,
                record_change=tx.record_change,
            )

            class _ObservedTx:
                def __getattr__(self, name):
                    return getattr(tx, name)

                def record_change(self, **kwargs):
                    tx.record_change(**kwargs)
                    scope.observe(
                        EmittedAudit(
                            entity_type=str(kwargs["entity_type"]),
                            entity_id=str(kwargs["entity_id"]),
                            action=str(kwargs["action"]),
                        )
                    )

            changed = operation(_ObservedTx())
            property_id = (
                changed.property_id
                if isinstance(changed, Space)
                else changed.id
                if isinstance(changed, Property)
                else command.target_id
            )
            raw = tx.property_views_for_ids([property_id])[0]
            effective = before != inventory_state(raw)
            revised = replace(
                raw[0],
                property_revision=command.expected_revision + int(effective),
                updated_at=now if effective else raw[0].updated_at,
            )
            if revised != raw[0]:
                tx.replace_property(revised)
            raw = (revised, *raw[1:])
            after = inventory_state(raw)
            operation_id = str(uuid4())
            if isinstance(changed, Space):
                result = {
                    **changed.to_dict(),
                    "propertyRevision": revised.property_revision,
                    "asOf": now,
                    "effectiveLocalDate": as_of.astimezone(ZoneInfo(revised.time_zone))
                    .date()
                    .isoformat(),
                }
            else:
                result = self._inventory_view(tx, raw, as_of)
            result["operationId"] = operation_id
            receipt = {
                "id": operation_id,
                "property_id": property_id,
                "action": command.action,
                "idempotency_key": command.idempotency_key,
                "expected_revision": command.expected_revision,
                "result_revision": revised.property_revision,
                "effective": int(effective),
                "request_json": request,
                "request_fingerprint": request_hash,
                "response_json": canonical_json(result),
                "response_fingerprint": fingerprint(canonical_json(result)),
                "correlation_id": correlation_id,
                "created_at": now,
            }
            scope.emit_chain_snapshot(
                property_id,
                before=before,
                after=after,
                reason="inventory_command_applied",
            )
            scope.verify_before_commit(
                effective=effective,
                aggregate_entity_id=property_id,
                ctx=VariantContext(
                    row=receipt,
                    request=loads(request),
                    response=result,
                    previous=before,
                ),
            )
            tx.insert_inventory_operation(receipt)
            tx.record_change(
                entity_type=INVENTORY_RECEIPT_ADAPTER.operation_entity_type,
                entity_id=operation_id,
                action=INVENTORY_RECEIPT_ADAPTER.operation_audit_action,
                before=None,
                after=dict(INVENTORY_RECEIPT_ADAPTER.marker_snapshot_fn(receipt)),
                reason="inventory_command_recorded",
                correlation_id=correlation_id,
            )
            return result

        return self._not_found_from_key_error(write)

    def get_inventory_operation(
        self,
        *,
        operation_id: str | None = None,
        idempotency_key: str | None = None,
        property_id: str | None = None,
    ) -> dict[str, object]:
        if (operation_id is None) == (idempotency_key is None):
            raise PortfolioError("Supply exactly one operation identity.")
        operation = self.unit_of_work.read(
            lambda tx: tx.inventory_operation(
                operation_id=operation_id, idempotency_key=idempotency_key
            )
        )
        if operation is None or (
            property_id is not None and operation["property_id"] != property_id
        ):
            raise PortfolioNotFoundError("Inventory operation was not found.")
        return {
            "operationId": operation["id"],
            "propertyId": operation["property_id"],
            "action": operation["action"],
            "idempotencyKey": operation["idempotency_key"],
            "expectedPropertyRevision": operation["expected_revision"],
            "propertyRevision": operation["result_revision"],
            "effective": bool(operation["effective"]),
            "correlationId": operation["correlation_id"],
            "committedAt": operation["created_at"],
            "result": loads(operation["response_json"]),
        }

    @staticmethod
    def _new_ownerships(
        property_id: str, inputs: tuple[OwnershipInput, ...], starts_on: str, now: str
    ) -> list[PropertyOwnership]:
        return [
            PropertyOwnership(
                id=str(uuid4()),
                property_id=property_id,
                owner_kind=item.owner_kind,
                party_id=item.party_id,
                share_basis_points=item.share_basis_points,
                starts_on=starts_on,
                ends_on=None,
                created_at=now,
                ended_at=None,
            )
            for item in inputs
        ]

    @staticmethod
    def _new_spaces(property_id: str, command: PropertyCreateCommand, now: str) -> list[Space]:
        space_kind = (
            "whole_home"
            if command.inventory_layout == "single_space"
            else ("whole_office" if command.inventory_layout == "whole_office" else "office_suite")
        )
        return [
            Space(
                id=str(uuid4()),
                property_id=property_id,
                space_kind=space_kind,
                display_name=item.display_name,
                normalized_name=_space_name_key(item.display_name),
                suite_or_floor=item.suite_or_floor,
                notes=item.notes,
                status="active",
                created_at=now,
                updated_at=now,
                status_revision=0,
                archived_at=None,
                archived_by_property_operation_id=None,
            )
            for item in command.spaces or ()
        ]

    @staticmethod
    def _insert_initial_statuses(
        transaction: PortfolioTransaction,
        space: Space,
        command: SpaceCreateCommand,
        **inputs: Unpack[InsertInitialStatusesInputs],
    ) -> None:
        validate_keywords(InsertInitialStatusesInputs, inputs)
        now = inputs["now"]
        correlation_id = inputs["correlation_id"]
        effective_on = inputs["effective_on"]
        occupancy_command = command.initial_occupancy or OccupancyCommand("unknown", effective_on)
        if occupancy_command.effective_on > effective_on:
            raise PortfolioError("Initial occupancy cannot begin in the future.")
        if availability_command := command.initial_availability:
            if (
                availability_command.available_on is not None
                and availability_command.available_on < effective_on
            ):
                raise PortfolioError(_PAST_AVAILABILITY_DATE)
        availability_command = command.initial_availability or AvailabilityCommand("unknown")
        period = SpaceOccupancyPeriod(
            str(uuid4()),
            space.id,
            occupancy_command.occupancy_status,
            occupancy_command.effective_on,
            None,
            "valid",
            None,
            "manual",
            None,
            occupancy_command.note,
            now,
            None,
            None,
        )
        availability = SpaceAvailability(
            space.id,
            availability_command.availability_status,
            availability_command.available_on,
            "manual",
            None,
            availability_command.note,
            now,
        )
        transaction.insert_occupancy_period(period)
        transaction.insert_availability(availability)
        transaction.record_change(
            entity_type="space_occupancy",
            entity_id=period.id,
            action="created",
            before=None,
            after=period.to_dict(),
            reason="occupancy_initialized",
            correlation_id=correlation_id,
        )
        transaction.record_change(
            entity_type="space_availability",
            entity_id=space.id,
            action="created",
            before=None,
            after=availability.to_dict(),
            reason="availability_initialized",
            correlation_id=correlation_id,
        )

    def _archive_readiness(
        self,
        transaction: PortfolioTransaction,
        current: Property,
        spaces: list[Space],
        period_map: dict[str, list[SpaceOccupancyPeriod]],
        as_of: datetime,
    ) -> dict[str, object]:
        today = as_of.astimezone(ZoneInfo(current.time_zone)).date().isoformat()
        signed_leases = transaction.signed_leases(
            [space.id for space in spaces if space.status == "active"]
        )
        return {
            "blockers": transaction.property_archive_conflicts(current.id)
            if current.status == "active"
            else [],
            "rentals": [
                {
                    "id": space.id,
                    "displayName": space.display_name,
                    "status": space.status,
                    "restoresWithProperty": space.archived_by_property_operation_id is not None,
                    "blockers": self._space_archive_blockers(
                        period_map.get(space.id, []), today, signed_leases.get(space.id, [])
                    ),
                    "signedLeaseIds": signed_leases.get(space.id, []),
                }
                for space in spaces
            ],
        }

    @classmethod
    def _assert_space_can_archive(
        cls,
        transaction: PortfolioTransaction,
        space: Space,
        today: str,
        signed_leases: list[str],
    ) -> None:
        blockers = cls._space_archive_blockers(
            transaction.occupancy_periods(space.id), today, signed_leases
        )
        if blockers:
            raise PortfolioError(blockers[0])

    @staticmethod
    def _space_archive_blockers(
        periods: list[SpaceOccupancyPeriod], today: str, signed_leases: list[str]
    ) -> list[str]:
        blockers = []
        if signed_leases:
            blockers.append("Resolve the signed lease before archiving this rental.")
        if any(
            item.record_state == "valid"
            and item.occupancy_status == "occupied"
            and item.starts_on <= today
            and (item.ends_on is None or item.ends_on > today)
            for item in periods
        ):
            blockers.append("An occupied space cannot be archived.")
        if any(item.record_state == "valid" and item.starts_on > today for item in periods):
            blockers.append("Cancel a scheduled occupancy change before archiving this space.")
        return blockers

    @staticmethod
    def _space_status_view(
        space: Space,
        periods: list[SpaceOccupancyPeriod],
        availability: SpaceAvailability | None,
        *,
        effective_on: str,
    ) -> dict[str, object]:
        try:
            return space_status_view(space, periods, availability, effective_on=effective_on)
        except RuntimeError as error:
            raise PortfolioError(str(error)) from error

    def _with_statuses(
        self,
        record: dict[str, object],
        spaces: list[Space],
        period_map: dict[str, list[SpaceOccupancyPeriod]] | None = None,
        availability_map: dict[str, SpaceAvailability] | None = None,
        *,
        as_of: datetime | None = None,
    ) -> dict[str, object]:
        if period_map is None or availability_map is None:
            period_map, availability_map = self.unit_of_work.space_statuses(
                [space.id for space in spaces]
            )
        as_of = as_of or self._instant()
        effective_on = as_of.astimezone(ZoneInfo(str(record["timeZone"]))).date().isoformat()
        status_spaces = [
            self._temporal_status(
                self._space_status_view(
                    space,
                    period_map.get(space.id, []),
                    availability_map.get(space.id),
                    effective_on=effective_on,
                ),
                as_of,
                effective_on,
            )
            for space in spaces
        ]
        active = [item for item in status_spaces if item["status"] == "active"]
        occupancy = [item["currentOccupancy"]["occupancyStatus"] for item in active]
        availability = [item["availability"] for item in active]
        summary = {
            "activeSpaceCount": len(active),
            "occupiedCount": occupancy.count("occupied"),
            "vacantCount": occupancy.count("vacant"),
            "unknownOccupancyCount": occupancy.count("unknown"),
            "availableNowCount": sum(
                item["availabilityStatus"] == "available_now" for item in availability
            ),
            "availableLaterCount": sum(
                item["availabilityStatus"] == "available_on" for item in availability
            ),
            "nearestAvailableOn": min(
                (
                    item["availableOn"]
                    for item in availability
                    if item["availabilityStatus"] == "available_on"
                ),
                default=None,
            ),
            "needsAttentionCount": sum(
                item["currentOccupancy"]["occupancyStatus"] == "unknown"
                or item["availability"]["availabilityStatus"] == "unknown"
                for item in active
            ),
        }
        return {
            **record,
            "spaces": status_spaces,
            "statusSummary": summary,
            "asOf": as_of.isoformat(),
            "effectiveLocalDate": effective_on,
        }

    @staticmethod
    def _ensure_space_name_available(
        transaction: PortfolioTransaction,
        property_id: str,
        normalized_name: str,
        *,
        exclude_space_id: str | None = None,
    ) -> None:
        if any(
            item.normalized_name == normalized_name and item.id != exclude_space_id
            for item in transaction.spaces(property_id, active_only=True)
        ):
            raise PortfolioError("An active space with this name already exists in the property.")

    def _resolve_ownership_inputs(
        self,
        transaction: PortfolioTransaction,
        ownerships: tuple[OwnershipInput, ...],
        correlation_id: str,
        now: str,
    ) -> tuple[OwnershipInput, ...]:
        resolved = []
        for item in ownerships:
            if item.inline_party is not None:
                party = self.party_factory.create(item.inline_party, now)
                methods = prepare_contact_methods(party.id, item.inline_contacts, now)
                transaction.insert_party(party)
                transaction.insert_party_contacts(methods)
                transaction.record_change(
                    entity_type="party",
                    entity_id=party.id,
                    action="created",
                    before=None,
                    after=party.to_dict(),
                    reason="party_created",
                    correlation_id=correlation_id,
                )
                for method in methods:
                    transaction.record_change(
                        entity_type="party_contact_method",
                        entity_id=method.id,
                        action="created",
                        before=None,
                        after=method.to_audit_dict(),
                        reason="party_contact_created",
                        correlation_id=correlation_id,
                    )
                resolved.append(
                    replace(item, party_id=party.id, inline_party=None, inline_contacts=())
                )
            elif item.party_id is not None:
                party = transaction.get_party(item.party_id)
                if party is None or party.archived_at is not None:
                    raise PortfolioError("Each client owner must be an active saved party.")
                resolved.append(item)
            else:
                resolved.append(item)
        return tuple(resolved)

    def _property_view(
        self,
        property: Property,
        ownerships: list[PropertyOwnership],
        parties: dict[str, Party],
        spaces: list[Space] | None = None,
        *,
        as_of: datetime | None = None,
    ) -> dict[str, object]:
        instant = as_of or self._instant()
        current = sorted(
            (
                item
                for item in ownerships
                if active_on(item, instant.astimezone(ZoneInfo(property.time_zone)).date())
            ),
            key=lambda item: (
                -(item.share_basis_points if item.share_basis_points is not None else -1),
                0 if item.owner_kind == "local_operator" else 1,
                parties[item.party_id].display_name.casefold()
                if item.party_id and item.party_id in parties
                else "",
                item.starts_on,
                item.id,
            ),
        )
        return {
            **property.to_dict(),
            "ownershipContext": ownership_context(current),
            "ownerships": [item.to_dict(parties.get(item.party_id)) for item in current],
            "spaces": [item.to_dict() for item in spaces or []],
        }

    def _archive_property_spaces(self, transaction, property_id, today, now, correlation_id):
        spaces = transaction.spaces(property_id, active_only=True)
        signed_leases = transaction.signed_leases([space.id for space in spaces])
        for space in spaces:
            self._assert_space_can_archive(
                transaction, space, today, signed_leases.get(space.id, [])
            )
            archived_space = replace(
                space,
                status="archived",
                updated_at=now,
                archived_at=now,
                archived_by_property_operation_id=correlation_id,
            )
            transaction.replace_space(archived_space)
            transaction.record_change(
                entity_type="space",
                entity_id=space.id,
                action="status_changed",
                before=space.to_dict(),
                after=archived_space.to_dict(),
                reason="property_archived",
                correlation_id=correlation_id,
            )

    def _restore_property_spaces(self, transaction, property_id, now, correlation_id):
        for space in transaction.spaces(property_id):
            if space.archived_by_property_operation_id is not None:
                self._ensure_space_name_available(
                    transaction,
                    property_id,
                    space.normalized_name,
                    exclude_space_id=space.id,
                )
                restored_space = replace(
                    space,
                    status="active",
                    updated_at=now,
                    archived_at=None,
                    archived_by_property_operation_id=None,
                )
                transaction.replace_space(restored_space)
                transaction.record_change(
                    entity_type="space",
                    entity_id=space.id,
                    action="status_changed",
                    before=space.to_dict(),
                    after=restored_space.to_dict(),
                    reason="property_restored",
                    correlation_id=correlation_id,
                )

    def _inventory_target(self, tx, command, as_of):
        before = None
        if command.action != "create_property":
            target_id = command.target_id
            if command.action in {"patch_space", "archive_space", "restore_space"}:
                space = tx.get_space(target_id)
                if space is None:
                    raise PortfolioNotFoundError("Space was not found.")
                target_id = space.property_id
            records = tx.property_views_for_ids([target_id])
            if not records:
                raise PortfolioNotFoundError("Property was not found.")
            before = inventory_state(records[0])
            property = records[0][0]
            if property.property_revision != command.expected_revision:
                raise PortfolioConflictError(
                    "Property inventory changed; review the current state.",
                    code="portfolio_inventory_revision_conflict",
                    current_status=self._inventory_view(tx, records[0], as_of),
                )
        return before


def _validate_property_filters(
    status, ownership_context_filter, occupancy_filter, availability_filter
):
    if status is not None and status not in {"active", "archived"}:
        raise PortfolioError("Property status is invalid.")
    if ownership_context_filter is not None and ownership_context_filter not in {
        "self_owned",
        "managed_for_owner",
        "mixed",
    }:
        raise PortfolioError("Ownership context is invalid.")
    if occupancy_filter is not None and occupancy_filter not in {"occupied", "vacant", "unknown"}:
        raise PortfolioError("Occupancy status is invalid.")
    if availability_filter is not None and availability_filter not in {
        "available_now",
        "available_on",
        "not_available",
        "unknown",
    }:
        raise PortfolioError("Leasing status is invalid.")


def _required(value: object, label: str, limit: int) -> str:
    if not isinstance(value, str) or not (result := value.strip()) or len(result) > limit:
        raise PortfolioError(f"{label} must contain 1 to {limit} characters.")
    return result


def _optional(value: object, label: str, limit: int) -> str | None:
    if value is None:
        return None
    return _required(value, label, limit)


def _validate_us_postal_code(country_code: str, postal_code: str | None) -> None:
    if (
        country_code == "US"
        and postal_code is not None
        and not re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", postal_code)
    ):
        raise PortfolioError(
            "US postal code must be 5 digits or ZIP+4 (e.g., 94105 or 94105-1234)."
        )


def _normalize_property_identity(command: object) -> dict[str, str | None]:
    country_value = getattr(command, "country_code")
    if (
        not isinstance(country_value, str)
        or len((country := country_value.strip())) != 2
        or not country.isalpha()
    ):
        raise PortfolioError("Country code must be a two-letter code.")
    return {
        "display_name": _required(getattr(command, "display_name"), "Property display name", 240),
        "address_line_1": _required(getattr(command, "address_line_1"), "Address line 1", 240),
        "address_line_2": _optional(getattr(command, "address_line_2"), "Address line 2", 240),
        "city": _required(getattr(command, "city"), "City", 120),
        "region": _optional(getattr(command, "region"), "Region", 120),
        "postal_code": _optional(getattr(command, "postal_code"), "Postal code", 40),
        "country_code": country.upper(),
        "notes": _optional(getattr(command, "notes"), "Notes", 4000),
    }


def _space_name_key(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def _validate_ownerships(items: tuple[OwnershipInput, ...]) -> None:
    if not isinstance(items, tuple) or not items:
        raise PortfolioError("At least one ownership relationship is required.")
    if not all(isinstance(item, OwnershipInput) for item in items):
        raise PortfolioError("Each ownership relationship must be a valid ownership input.")
    try:
        validate_ownership_shares([item.share_basis_points for item in items])
    except ValueError as error:
        raise PortfolioError(str(error)) from error
    local = [item for item in items if item.owner_kind == "local_operator"]
    clients = [
        item.party_id
        for item in items
        if item.owner_kind == "client_owner" and item.party_id is not None
    ]
    if len(local) > 1 or len(set(clients)) != len(clients):
        raise PortfolioError("Ownership relationships must not contain duplicates.")


def _validate_inventory(
    property_type: object,
    inventory_layout: object,
    spaces: object,
) -> tuple[str, str, tuple[SpaceCreateCommand, ...]]:
    if property_type not in {"single_family_home", "condo", "townhome", "office"}:
        raise PortfolioError("Property type must be a supported residential or office type.")
    if inventory_layout is None:
        inventory_layout = "whole_office" if property_type == "office" else "single_space"
    if property_type == "office":
        allowed = {"whole_office", "office_suites"}
    else:
        allowed = {"single_space"}
    if inventory_layout not in allowed:
        raise PortfolioError("Property type and inventory layout are incompatible.")
    if spaces is None:
        spaces = _default_spaces(inventory_layout)
    if (
        not isinstance(spaces, tuple)
        or not spaces
        or not all(isinstance(item, SpaceCreateCommand) for item in spaces)
    ):
        raise PortfolioError("Inventory spaces must be a nonempty set of valid space commands.")
    names = [_space_name_key(item.display_name) for item in spaces]
    if len(set(names)) != len(names):
        raise PortfolioError("Active space names must be unique within a property.")
    if inventory_layout != "office_suites" and len(spaces) != 1:
        raise PortfolioError("This property layout has exactly one rentable space.")
    return property_type, inventory_layout, spaces


def _date(value: object) -> str:
    if not isinstance(value, str):
        raise PortfolioError("Effective date is required.")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise PortfolioError("Effective date must be ISO-8601 date text.") from error


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _encode_property_cursor(record: dict[str, object]) -> str:
    return urlsafe_b64encode(
        dumps((str(record["displayName"]), str(record["id"]))).encode()
    ).decode()


def _property_cursor(value: str) -> tuple[str, str]:
    try:
        name, property_id = loads(urlsafe_b64decode(value.encode()).decode())
    except (TypeError, ValueError, UnicodeDecodeError) as error:
        raise PortfolioError("Property cursor is invalid.") from error
    if not isinstance(name, str) or not isinstance(property_id, str) or not name or not property_id:
        raise PortfolioError("Property cursor is invalid.")
    return name, property_id


def _end_ownerships(transaction, existing, extending_initial, effective, audit):
    now, correlation_id = audit
    for item in existing:
        if not extending_initial and effective < item.starts_on:
            raise PortfolioError("Ownership effective date cannot precede an active relationship.")
        ended = replace(
            item,
            ends_on=item.starts_on if extending_initial else effective,
            ended_at=now,
        )
        transaction.end_ownership(ended)
        transaction.record_change(
            entity_type="property_ownership",
            entity_id=item.id,
            action="ended",
            before=item.to_dict(),
            after=ended.to_dict(),
            reason=(
                "same_day_ownership_superseded"
                if ended.starts_on == ended.ends_on
                else "ownership_replaced"
            ),
            correlation_id=correlation_id,
        )


def _validate_inventory_replay(retained, request_hash, request):
    if retained["request_fingerprint"] != request_hash or retained["request_json"] != request:
        raise PortfolioConflictError(
            "The key belongs to a different inventory command.",
            code="portfolio_inventory_payload_conflict",
        )


def _extending_initial_ownership(transaction, property_id, effective, today):
    future = transaction.future_ownerships(property_id, effective)
    extending_initial = False
    if future:
        all_rows = transaction.all_ownerships(property_id)
        has_scheduled_future = any(item.starts_on > today for item in future)
        has_prior_history = any(
            item.ends_on is not None and item.ends_on > item.starts_on for item in all_rows
        )
        if has_scheduled_future:
            raise PortfolioError(
                "Ownership changes cannot be scheduled before an existing future change."
            )
        if (
            effective > today
            or has_prior_history
            or transaction.ownerships_at(property_id, effective)
        ):
            raise PortfolioError("Ownership effective date cannot precede an active relationship.")
        extending_initial = True
    return extending_initial, future


def _manual_occupancy_for_change(transaction, space_id, command):
    periods = transaction.occupancy_periods(space_id)
    valid = [item for item in periods if item.record_state == "valid"]
    if any(
        item.source_kind != "manual" and item.starts_on >= command.effective_on for item in valid
    ):
        raise PortfolioConflictError(
            "A source-owned occupancy transition conflicts with this change."
        )
    if any(item.starts_on == command.effective_on for item in valid):
        raise PortfolioError("A transition already exists for this effective date.")
    if any(item.starts_on > command.effective_on for item in valid):
        raise PortfolioError("Cancel a later scheduled transition before inserting this change.")
    active = next(
        (
            item
            for item in valid
            if item.starts_on <= command.effective_on
            and (item.ends_on is None or item.ends_on > command.effective_on)
        ),
        None,
    )
    if active is None:
        raise PortfolioError("Occupancy timeline has no applicable period.")
    if active.source_kind != "manual":
        raise PortfolioConflictError("Source-owned occupancy must be changed by its owning module.")
    return active


def _previous_scheduled_period(periods, period, command, today):
    future = [item for item in periods if item.record_state == "valid" and item.starts_on > today]
    if period.source_kind != "manual":
        raise PortfolioConflictError(
            "Source-owned occupancy transitions must be changed by their owning module."
        )
    if (
        period.record_state != "valid"
        or not future
        or period.id != max(future, key=lambda item: item.starts_on).id
    ):
        raise PortfolioError("Only the latest future manual transition can be rescheduled.")
    if command.effective_on <= today:
        raise PortfolioError("A scheduled transition must remain in the future.")
    previous = next(
        (
            item
            for item in periods
            if item.record_state == "valid" and item.ends_on == period.starts_on
        ),
        None,
    )
    if previous is None:
        raise PortfolioError("Scheduled occupancy has no preceding period.")
    if command.effective_on <= previous.starts_on:
        raise PortfolioError("A rescheduled transition cannot precede its prior occupancy period.")
    if period.ends_on is not None and command.effective_on >= period.ends_on:
        raise PortfolioError(
            "A rescheduled transition must remain before its following transition."
        )
    return previous


def _validate_classification(current, availability, command):
    if current is None or availability is None:
        raise PortfolioError("Space status records are missing.")
    # Validate both requested axes before writing either one so conflict
    # snapshots describe committed state, never a partial classification.
    if command.occupancy is not None:
        if current.source_kind != "manual":
            raise PortfolioConflictError(
                "Source-owned occupancy must be changed by its owning module."
            )
        if current.occupancy_status != "unknown":
            raise PortfolioConflictError("Occupancy is already classified.")
    if command.availability is not None:
        if availability.source_kind != "manual":
            raise PortfolioConflictError(
                "Source-owned availability must be changed by its owning module."
            )
        if availability.availability_status != "unknown":
            raise PortfolioConflictError("Availability is already classified.")


def _default_spaces(inventory_layout):
    if inventory_layout == "single_space":
        spaces = (SpaceCreateCommand("Whole home"),)
    elif inventory_layout == "whole_office":
        spaces = (SpaceCreateCommand("Whole office"),)
    else:
        raise PortfolioError("An office-suites property requires one or more suites.")
    return spaces


class PropertyFilters(TypedDict, total=False):
    status: str | None
    ownership_context_filter: str | None
    occupancy_filter: str | None
    availability_filter: str | None
    needs_attention: bool | None


class ListPropertiesInputs(PropertyFilters, total=False):
    as_of: datetime | None


class PagePropertiesInputs(PropertyFilters, total=False):
    page_size: int
    cursor: str | None


class PrepareStatusMutationInputs(TypedDict):
    expected_revision: int
    idempotency_key: str
    payload: dict[str, object]
    as_of: datetime


class StatusMutationFinishInputs(TypedDict):
    now: str
    idempotency_key: str
    fingerprint: str
    result: dict[str, object]


class _RequiredFinishManualStatusInputs(TypedDict):
    as_of: datetime
    today: str
    idempotency_key: str
    fingerprint: str


class FinishManualStatusInputs(_RequiredFinishManualStatusInputs, total=False):
    availability: SpaceAvailability | None


class ReplaceOwnershipsInputs(TypedDict, total=False):
    schedule_from: str | None
    schedule_action: str | None
    confirmed: bool | None


class EditScheduledOwnershipInputs(TypedDict):
    scheduled: str
    effective: str
    today: str
    action: str
    now: str
    correlation_id: str


class InsertInitialStatusesInputs(TypedDict):
    now: str
    correlation_id: str
    effective_on: str
