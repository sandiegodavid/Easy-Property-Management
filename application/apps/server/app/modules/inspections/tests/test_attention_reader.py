"""Inspection attention reader tests for Needs action and Upcoming Home queues."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from app.modules.inspections.infrastructure.attention_reader import SQLiteInspectionAttentionReader
from app.modules.inspections.infrastructure.command_models import InspectionCommandOperationModel
from app.modules.inspections.infrastructure.sqlalchemy_models import ConditionReportModel
from app.modules.leases.infrastructure.location_relation import SQLiteLeaseLocationRelation
from app.modules.leases.infrastructure.sqlalchemy_models import LeaseModel
from app.modules.portfolio.infrastructure.location_relations import SQLitePortfolioLocationRelations
from app.modules.portfolio.infrastructure.sqlalchemy_models import PropertyModel, SpaceModel
from app.platform.attention_reads import AttentionWindow
from app.platform.sqlite_engine import create_sqlite_engine

# 2026-10-12T18:00:00Z -> 2026-10-12 in America/Los_Angeles
NOW = datetime(2026, 10, 12, 18, tzinfo=UTC)


def identity(number: int) -> str:
    return str(UUID(int=number))


@pytest.fixture
def database(tmp_path):
    engine = create_sqlite_engine(tmp_path / "inspections.sqlite")
    for model in (
        PropertyModel,
        SpaceModel,
        LeaseModel,
        ConditionReportModel,
        InspectionCommandOperationModel,
    ):
        model.__table__.create(engine)
    with engine.begin() as connection:
        connection.execute(
            PropertyModel.__table__.insert(),
            dict(
                id=identity(100),
                display_name="Oakridge",
                address_line_1="1 Main",
                city="City",
                country_code="US",
                time_zone="America/Los_Angeles",
                status="active",
                property_type="office",
                inventory_layout="office_suites",
                created_at=NOW.isoformat(),
                updated_at=NOW.isoformat(),
            ),
        )
        connection.execute(
            SpaceModel.__table__.insert(),
            dict(
                id=identity(200),
                property_id=identity(100),
                space_kind="office_suite",
                display_name="Suite 1",
                normalized_name="suite 1",
                status="active",
                created_at=NOW.isoformat(),
                updated_at=NOW.isoformat(),
            ),
        )
    return engine


def _insert_lease(
    connection,
    lease_num: int,
    *,
    status: str = "executed",
    occupancy_starts_on: str = "2026-10-12",
    actual_move_out_on: str | None = None,
):
    connection.execute(
        LeaseModel.__table__.insert(),
        dict(
            id=identity(lease_num),
            space_id=identity(200),
            lease_kind="commercial",
            status=status,
            executed_on="2026-10-01",
            end_reason="contract_completed" if status == "ended" else None,
            lease_revision=1,
            contract_starts_on="2026-10-01",
            contract_ends_on="2027-09-30",
            occupancy_starts_on=occupancy_starts_on,
            actual_move_out_on=actual_move_out_on,
            rent_amount_minor=150000,
            rent_currency="USD",
            due_day_of_month=1,
            grace_period_days=5,
            late_fee_rule_type="none",
            security_deposit_target_minor=150000,
            created_at=NOW.isoformat(),
            updated_at=NOW.isoformat(),
        ),
    )


def _insert_report(
    connection,
    report_num: int,
    lease_num: int,
    *,
    kind: str,
    status: str,
):
    connection.execute(
        ConditionReportModel.__table__.insert(),
        dict(
            id=identity(report_num),
            lease_id=identity(lease_num),
            space_id=identity(200),
            report_kind=kind,
            status=status,
            walkthrough_on="2026-10-12",
            conducted_by="Operator",
            tenant_presence="present",
            created_at=NOW.isoformat(),
            updated_at=NOW.isoformat(),
        ),
    )


def _reader():
    return SQLiteInspectionAttentionReader(
        SQLiteLeaseLocationRelation(SQLitePortfolioLocationRelations())
    )


def test_pre_move_in_overdue_due_today_and_upcoming(database):
    with database.begin() as connection:
        _insert_lease(connection, 1, occupancy_starts_on="2026-10-10")  # overdue
        _insert_lease(connection, 2, occupancy_starts_on="2026-10-12")  # due_today
        _insert_lease(connection, 3, occupancy_starts_on="2026-10-15")  # upcoming (within 7d)
        _insert_lease(connection, 4, occupancy_starts_on="2026-11-20")  # beyond 7d horizon

    reader = _reader()
    with database.connect() as connection:
        needs_action = reader.attention(
            connection, AttentionWindow(NOW, "needs_action", horizon_days=7, limit=10)
        )
        upcoming = reader.attention(
            connection, AttentionWindow(NOW, "upcoming", horizon_days=7, limit=10)
        )

    assert needs_action.matching_total == 2
    assert [f.reasons[0].code for f in needs_action.candidates] == ["overdue", "due_today"]
    assert all(f.inspection_kind == "pre_move_in" for f in needs_action.candidates)
    assert all(f.inspection_action == "start" for f in needs_action.candidates)

    assert upcoming.matching_total == 1
    assert upcoming.candidates[0].lease_id == UUID(identity(3))
    assert upcoming.candidates[0].reasons[0].code == "scheduled"


def test_draft_post_move_out_and_comparison_review(database):
    with database.begin() as connection:
        _insert_lease(connection, 10, status="ended", actual_move_out_on="2026-10-11")
        _insert_report(connection, 501, 10, kind="pre_move_in", status="finalized")
        _insert_report(connection, 502, 10, kind="post_move_out", status="draft")

        _insert_lease(connection, 11, status="ended", actual_move_out_on="2026-10-11")
        _insert_report(connection, 503, 11, kind="pre_move_in", status="finalized")
        _insert_report(connection, 504, 11, kind="post_move_out", status="finalized")

    reader = _reader()
    with database.connect() as connection:
        page = reader.attention(
            connection, AttentionWindow(NOW, "needs_action", horizon_days=7, limit=10)
        )

    assert page.matching_total == 2
    by_lease = {f.lease_id: f for f in page.candidates}
    assert by_lease[UUID(identity(10))].inspection_kind == "post_move_out"
    assert by_lease[UUID(identity(10))].inspection_action == "continue"
    assert by_lease[UUID(identity(10))].report_id == UUID(identity(502))
    assert by_lease[UUID(identity(10))].reasons[0].code == "inspection_draft"

    assert by_lease[UUID(identity(11))].inspection_kind == "comparison"
    assert by_lease[UUID(identity(11))].inspection_action == "review"
    assert by_lease[UUID(identity(11))].reasons[0].code == "inspection_review"
