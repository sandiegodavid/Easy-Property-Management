"""Explicit fixture commands; real public service signatures remain unchanged."""

from pathlib import Path
from uuid import uuid4

from app.modules.parties.application.service import PartyCreateCommand, PartyIdentityService
from app.modules.parties.domain.models import Party
from app.modules.parties.infrastructure.unit_of_work import (
    SQLitePartyReadOperations,
    SQLitePartyUnitOfWork,
)
from app.modules.portfolio.application.service import PortfolioService
from app.modules.portfolio.infrastructure.unit_of_work import (
    SQLitePortfolioPartyRoleActivityGuard,
)


def _party_service(service: PortfolioService) -> PartyIdentityService:
    uow = service.unit_of_work
    db_path = Path(str(uow.engine.url.database))
    guards = (SQLitePortfolioPartyRoleActivityGuard(), *uow.party_role_guards)
    party_uow = SQLitePartyUnitOfWork(db_path, uow.recorder, (), guards)
    return PartyIdentityService(party_uow, SQLitePartyReadOperations(party_uow))


def create_party(service: PortfolioService, command: PartyCreateCommand) -> Party:
    parties = _party_service(service)
    result = parties.create(
        command,
        expected_revision=0,
        idempotency_key=str(uuid4()),
        confirmed_new_party=True,
    )
    party, _ = parties.get(str(result["id"]))
    return party


def archive_party(service: PortfolioService, party_id: str, *, confirmed: bool = True) -> Party:
    parties = _party_service(service)
    current, _ = parties.get(party_id)
    parties.archive(
        party_id,
        confirmed=confirmed,
        expected_revision=current.revision,
        idempotency_key=str(uuid4()),
    )
    party, _ = parties.get(party_id)
    return party


def restore_party(service: PortfolioService, party_id: str) -> Party:
    parties = _party_service(service)
    current, _ = parties.get(party_id)
    parties.restore(
        party_id,
        expected_revision=current.revision,
        idempotency_key=str(uuid4()),
    )
    party, _ = parties.get(party_id)
    return party


def inventory_command(service: PortfolioService, action: str, *args, **kwargs):
    """Supply concurrency metadata explicitly at each fixture call site."""
    if action == "create_property":
        revision = 0
    else:
        target_id = args[0]
        if action in {"patch_space", "archive_space", "restore_space"}:
            space = service.unit_of_work.get_space(target_id)
            target_id = space.property_id if space else target_id
        property = service.unit_of_work.get_property(target_id)
        revision = property.property_revision if property else 0
    kwargs.setdefault("expected_revision", revision)
    kwargs.setdefault("idempotency_key", str(uuid4()))
    result = getattr(service, action)(*args, **kwargs)
    if action == "replace_ownerships":
        return result
    if action in {"add_space", "patch_space", "archive_space", "restore_space"}:
        return service.unit_of_work.get_space(result["id"])
    return service.unit_of_work.get_property(result["id"])
