"""Tenant role use cases over shared party identities and contacts."""

import json
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime

from app.modules.parties.application.service import (
    ContactMethodCommand,
    PartyCreateCommand,
    PartyFactory,
    PartyValidationError,
    PartyConflictError,
    prepare_contact_methods,
)
from app.modules.tenants.application.ports import TenantTransaction, TenantUnitOfWork
from app.modules.tenants.domain.models import TenantProfile
from app.modules.parties.domain.official_ids import OfficialId, official_ids, official_ids_from_api

from app.modules.tenants.application.commands import TenantCommand, execute_tenant_command
from app.platform.command_history import EmittedAudit
from app.modules.tenants.application.errors import (
    TenantConflictError,
    TenantError,
    TenantNotFoundError,
)
from app.modules.parties.application.identity_commands import identifier as validate_identifier


class PossibleDuplicatePartyError(TenantConflictError):
    def __init__(self, candidate_party_ids: list[str]):
        super().__init__("A possible duplicate party requires explicit confirmation.")
        self.candidate_party_ids = candidate_party_ids


_UNSET = object()


@dataclass(frozen=True)
class TenantCreateCommand:
    party_kind: str
    display_name: str
    contacts: tuple[ContactMethodCommand, ...] = ()
    notes: str | None = None
    do_not_contact: bool = False
    confirmed_new_party: bool = False
    official_ids: tuple[OfficialId, ...] = ()

    def __post_init__(self):
        try:
            party = PartyCreateCommand(self.party_kind, self.display_name)
        except PartyValidationError as error:
            raise TenantError(str(error)) from error
        if not isinstance(self.do_not_contact, bool):
            raise TenantError("doNotContact must be a boolean.")
        if not isinstance(self.confirmed_new_party, bool):
            raise TenantError("confirmedNewParty must be a boolean.")
        if not isinstance(self.contacts, tuple) or not all(
            isinstance(item, ContactMethodCommand) for item in self.contacts
        ):
            raise TenantError("Contacts must be valid contact commands.")
        object.__setattr__(self, "party_kind", party.party_kind)
        object.__setattr__(self, "display_name", party.display_name)
        object.__setattr__(self, "notes", _optional(self.notes, "Notes", 4000))
        object.__setattr__(self, "official_ids", _ids(self.official_ids))


@dataclass(frozen=True)
class TenantProfilePatchCommand:
    preferred_contact_method_id: object = _UNSET
    do_not_contact: object = _UNSET
    notes: object = _UNSET
    official_ids: object = _UNSET

    def __post_init__(self) -> None:
        if all(
            value is _UNSET
            for value in (
                self.preferred_contact_method_id,
                self.do_not_contact,
                self.notes,
                self.official_ids,
            )
        ):
            raise TenantError("At least one tenant profile field must be supplied.")
        if self.do_not_contact is not _UNSET and not isinstance(self.do_not_contact, bool):
            raise TenantError("doNotContact must be a boolean.")
        if (
            self.preferred_contact_method_id is not _UNSET
            and self.preferred_contact_method_id is not None
        ):
            if not isinstance(self.preferred_contact_method_id, str) or not (
                identifier := self.preferred_contact_method_id.strip()
            ):
                raise TenantError("Preferred contact method ID must be nonblank or null.")
            object.__setattr__(self, "preferred_contact_method_id", identifier)
            try:
                validate_identifier(identifier)
            except ValueError as error:
                raise TenantError("Preferred contact method must be a canonical UUID.") from error
        if self.notes is not _UNSET:
            object.__setattr__(self, "notes", _optional(self.notes, "Notes", 4000))
        if self.official_ids is not _UNSET:
            object.__setattr__(self, "official_ids", _ids(self.official_ids))

    @classmethod
    def from_mapping(cls, values: dict[str, object]) -> "TenantProfilePatchCommand":
        return cls(
            preferred_contact_method_id=values.get("preferredContactMethodId", _UNSET),
            do_not_contact=values.get("doNotContact", _UNSET),
            notes=values.get("notes", _UNSET),
            official_ids=_api_ids(values["officialIds"]) if "officialIds" in values else _UNSET,
        )


class TenantService:
    def __init__(self, unit_of_work: TenantUnitOfWork, party_factory: PartyFactory):
        self.unit_of_work = unit_of_work
        self.party_factory = party_factory

    def create(
        self, command: TenantCreateCommand, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        if not isinstance(command, TenantCreateCommand):
            raise TenantError("A valid Tenant creation command is required.")
        identity = TenantCommand(
            "create", None, expected_revision, idempotency_key, asdict(command)
        )
        now = _now()

        def write(tx: TenantTransaction):
            def mutate(scope, _before, _correlation):
                try:
                    party = self.party_factory.create(
                        PartyCreateCommand(command.party_kind, command.display_name), now
                    )
                except PartyValidationError as error:
                    raise TenantError(str(error)) from error
                profile = TenantProfile(
                    party.id,
                    None,
                    command.do_not_contact,
                    command.notes,
                    now,
                    now,
                    None,
                    official_ids=command.official_ids,
                )
                try:
                    methods = prepare_contact_methods(party.id, command.contacts, now)
                except PartyConflictError as error:
                    raise TenantConflictError(str(error)) from error
                duplicates = tx.duplicate_party_ids(methods, 10)
                if duplicates and not command.confirmed_new_party:
                    raise PossibleDuplicatePartyError(duplicates)
                tx.insert_party(party)
                tx.insert_profile(profile)
                scope.emit(
                    EmittedAudit(
                        entity_type="party",
                        entity_id=party.id,
                        action="created",
                        before=None,
                        after=party.identity_snapshot(),
                    ),
                    reason="tenant_created",
                )
                scope.emit_chain_snapshot(
                    party.id,
                    before=None,
                    after=profile.to_dict(),
                    reason="tenant_created",
                )
                for item in methods:
                    tx.insert_method(item)
                    scope.emit(
                        EmittedAudit(
                            entity_type="party_contact_method",
                            entity_id=item.id,
                            action="created",
                            before=None,
                            after=item.to_audit_dict(),
                        ),
                        reason="party_contact_created",
                    )
                return profile, _view(party, profile, methods), True

            return execute_tenant_command(tx, identity, now=now, mutate=mutate)

        return self.unit_of_work.write(write)

    def designate(
        self,
        party_id: str,
        *,
        expected_revision: int,
        idempotency_key: str,
        notes: str | None = None,
    ) -> dict[str, object]:
        now = _now()
        notes = _optional(notes, "Notes", 4000)
        identity = TenantCommand(
            "designate", party_id, expected_revision, idempotency_key, {"notes": notes}
        )

        def write(tx: TenantTransaction):
            def mutate(scope, _before, _correlation):
                party = tx.party(party_id)
                if party is None:
                    raise KeyError
                if party.archived_at is not None:
                    raise TenantConflictError("An archived party cannot become a tenant.")
                if tx.profile(party_id) is not None:
                    raise TenantConflictError("Party already has a tenant profile.")
                profile = TenantProfile(party_id, None, False, notes, now, now, None)
                tx.insert_profile(profile)
                scope.emit_chain_snapshot(
                    party_id,
                    before=None,
                    after=profile.to_dict(),
                    reason="tenant_designated",
                )
                return profile, _view(party, profile, tx.methods(party_id)), True

            return execute_tenant_command(tx, identity, now=now, mutate=mutate)

        return self._write(write)

    def get(self, party_id: str) -> dict[str, object]:
        row = self.unit_of_work.get(party_id)
        if row is None:
            raise TenantNotFoundError("Tenant was not found.")
        return _view(*row)

    def list(
        self, *, archive_state: str = "active", search: str | None = None
    ) -> list[dict[str, object]]:
        if archive_state not in {"active", "archived", "all"}:
            raise TenantError("archiveState must be active, archived, or all.")
        return [
            _view(*row)
            for row in self.unit_of_work.list(
                archive_state=archive_state, search=_optional(search, "Search", 240)
            )
        ]

    def update_profile(
        self,
        party_id: str,
        command: TenantProfilePatchCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if not isinstance(command, TenantProfilePatchCommand):
            raise TenantError("A valid tenant profile patch is required.")
        now = _now()
        payload = {
            name: value
            for name, value in asdict(command).items()
            if getattr(command, name) is not _UNSET
        }
        identity = TenantCommand("patch", party_id, expected_revision, idempotency_key, payload)

        def write(tx: TenantTransaction):
            def mutate(scope, profile, _correlation):
                if profile is None:
                    raise KeyError
                _require_active(profile)
                methods = tx.methods(party_id)
                preferred = (
                    profile.preferred_contact_method_id
                    if command.preferred_contact_method_id is _UNSET
                    else command.preferred_contact_method_id
                )
                if preferred is not None and not any(
                    item.id == preferred and item.status == "active" for item in methods
                ):
                    raise TenantError(
                        "Preferred contact method must be an active method for this tenant."
                    )
                updated = replace(
                    profile,
                    preferred_contact_method_id=preferred,
                    do_not_contact=profile.do_not_contact
                    if command.do_not_contact is _UNSET
                    else command.do_not_contact,
                    notes=profile.notes if command.notes is _UNSET else command.notes,
                    official_ids=profile.official_ids
                    if command.official_ids is _UNSET
                    else command.official_ids,
                )
                if updated == profile:
                    return profile, _view(tx.party(party_id), profile, methods), False
                updated = replace(updated, updated_at=now, revision=profile.revision + 1)
                tx.replace_profile(updated)
                scope.emit_chain_snapshot(
                    party_id,
                    before=profile.to_dict(),
                    after=updated.to_dict(),
                    reason="tenant_profile_updated",
                )
                party = tx.party(party_id)
                return updated, _view(party, updated, methods), True

            return execute_tenant_command(tx, identity, now=now, mutate=mutate)

        return self._write(write)

    def archive_readiness(self, party_id: str) -> dict[str, object]:
        try:
            return {"leaseParticipation": self.unit_of_work.archive_readiness(party_id)}
        except KeyError as error:
            raise TenantNotFoundError("Tenant was not found.") from error

    def archive(
        self, party_id: str, *, confirmed: bool, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        return self._set_archived(party_id, confirmed, True, expected_revision, idempotency_key)

    def restore(
        self, party_id: str, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        return self._set_archived(party_id, True, False, expected_revision, idempotency_key)

    def _set_archived(self, party_id, confirmed, archive, expected_revision, idempotency_key):
        if confirmed is not True:
            raise TenantError("Archiving a tenant requires explicit confirmation.")
        now = _now()
        identity = TenantCommand(
            "archive" if archive else "restore",
            party_id,
            expected_revision,
            idempotency_key,
            {"confirmed": confirmed} if archive else {},
        )

        def write(tx: TenantTransaction):
            def mutate(scope, profile, _correlation):
                if profile is None:
                    raise KeyError
                if archive == (profile.archived_at is not None):
                    state = "archived" if archive else "active"
                    raise TenantConflictError(f"Tenant profile is already {state}.")
                if not archive:
                    party = tx.party(party_id)
                    if party is None or party.archived_at is not None:
                        raise TenantConflictError("Restore the party before restoring this tenant.")
                    if profile.preferred_contact_method_id and not any(
                        method.id == profile.preferred_contact_method_id
                        and method.status == "active"
                        for method in tx.methods(party_id)
                    ):
                        raise TenantConflictError(
                            "Restore the preferred contact method before restoring this tenant."
                        )
                if archive and tx.open_lease_participation(party_id):
                    raise TenantConflictError(
                        "A tenant with current or scheduled lease participation cannot be archived."
                    )
                updated = replace(
                    profile,
                    archived_at=now if archive else None,
                    updated_at=now,
                    revision=profile.revision + 1,
                )
                tx.replace_profile(updated)
                scope.emit_chain_snapshot(
                    party_id,
                    before=profile.to_dict(),
                    after=updated.to_dict(),
                    reason="tenant_archived" if archive else "tenant_restored",
                )
                return updated, _view(tx.party(party_id), updated, tx.methods(party_id)), True

            return execute_tenant_command(tx, identity, now=now, mutate=mutate)

        return self._write(write)

    def recover(self, *, operation_id=None, key=None):
        if (operation_id is None) == (key is None):
            raise TenantError("Choose one receipt identity.")
        try:
            validate_identifier(operation_id if operation_id is not None else key)
        except (ValueError, TypeError) as error:
            raise TenantError("Receipt identity must be a canonical UUID.") from error
        row = self.unit_of_work.operation(operation_id=operation_id, key=key)
        if row is None:
            raise TenantNotFoundError("Tenant command receipt was not found.")
        return json.loads(row["result_json"])

    def _write(self, operation):
        try:
            return self.unit_of_work.write(operation)
        except KeyError as error:
            raise TenantNotFoundError("Tenant was not found.") from error


def _require_active(profile):
    if profile.archived_at is not None:
        raise TenantConflictError(
            "Restore the tenant before modifying its profile or contact methods."
        )


def _view(party, profile, methods):
    return {
        **party.to_dict(),
        "revision": profile.revision,
        "partyRevision": party.revision,
        "profile": profile.to_dict(),
        "contactMethods": [item.to_dict() for item in methods],
    }


def _now():
    return datetime.now(UTC).isoformat()


def _optional(value, label, limit):
    if value is None:
        return None
    if not isinstance(value, str) or not (text := value.strip()) or len(text) > limit:
        raise TenantError(f"{label} must contain 1 to {limit} characters.")
    return text


def _ids(values):
    try:
        return official_ids(values)
    except (ValueError, TypeError, KeyError) as error:
        raise TenantError(str(error)) from error


def _api_ids(values):
    try:
        return official_ids_from_api(values)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise TenantError(
            "Enter valid masked official ID details; never a full ID number."
        ) from error
