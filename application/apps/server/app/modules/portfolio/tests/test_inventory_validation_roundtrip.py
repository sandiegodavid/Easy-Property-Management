"""Round-trip contract: every replace_ownerships branch must survive validation.

Regression coverage for the 2026-12-08 demo-a startup failure: the inventory
validator demanded a (property, ownership_changed) audit event for every
effective replace_ownerships receipt, but the scheduled reschedule/cancel
branch writes only property_ownership events. A workspace containing a
scheduled ownership edit therefore failed validate_latest_schema and could
not be opened after a restart. Each branch below is executed through the
real service and then put through the full workspace validation gate.
"""

from datetime import date, timedelta

import pytest

from app.modules.portfolio.application.service import (
    OwnershipInput,
    PartyCreateCommand,
    PropertyCreateCommand,
)
from app.modules.portfolio.tests import test_portfolio as fixtures
from app.platform.product_migrations import validate_latest_schema


@pytest.fixture
def case():
    value = fixtures.PortfolioTests()
    value.setUp()
    try:
        yield value
    finally:
        value.doCleanups()


def _create_property(case):
    owners = (
        OwnershipInput("local_operator", share_basis_points=6000),
        OwnershipInput(
            "client_owner",
            inline_party=PartyCreateCommand("individual", "Roundtrip Owner"),
            share_basis_points=4000,
        ),
    )
    return case.service.create_property(
        PropertyCreateCommand(
            "Roundtrip home",
            "20 Maple Street",
            "Portland",
            "US",
            "single_family_home",
            owners,
            region="OR",
        ),
        expected_revision=0,
        idempotency_key="roundtrip-create",
    )


def _inputs(created, first=5000, second=5000):
    owner = next(item["partyId"] for item in created["ownerships"] if item["partyId"])
    return (
        OwnershipInput("local_operator", share_basis_points=first),
        OwnershipInput("client_owner", owner, share_basis_points=second),
    )


def test_scheduled_reschedule_and_cancel_survive_workspace_validation(case):
    created = _create_property(case)
    inputs = _inputs(created)
    today = date.today()
    scheduled = (today + timedelta(days=30)).isoformat()
    rescheduled = (today + timedelta(days=45)).isoformat()
    second_schedule = (today + timedelta(days=60)).isoformat()

    # Schedule a future ownership change (direct future-dated replacement).
    result = case.service.replace_ownerships(
        created["id"],
        inputs,
        scheduled,
        expected_revision=created["propertyRevision"],
        idempotency_key="roundtrip-schedule",
    )
    validate_latest_schema(case.workspace.paths.database)

    # Reschedule it: writes only property_ownership created/updated events.
    result = case.service.replace_ownerships(
        created["id"],
        inputs,
        rescheduled,
        schedule_from=scheduled,
        schedule_action="reschedule",
        confirmed=True,
        expected_revision=result["propertyRevision"],
        idempotency_key="roundtrip-reschedule",
    )
    validate_latest_schema(case.workspace.paths.database)

    # Schedule another change, then cancel it: writes only
    # property_ownership updated events.
    result = case.service.replace_ownerships(
        created["id"],
        _inputs(created, 7000, 3000),
        second_schedule,
        expected_revision=result["propertyRevision"],
        idempotency_key="roundtrip-schedule-2",
    )
    validate_latest_schema(case.workspace.paths.database)

    case.service.replace_ownerships(
        created["id"],
        _inputs(created, 7000, 3000),
        second_schedule,
        schedule_from=second_schedule,
        schedule_action="cancel",
        confirmed=True,
        expected_revision=result["propertyRevision"],
        idempotency_key="roundtrip-cancel",
    )
    validate_latest_schema(case.workspace.paths.database)
