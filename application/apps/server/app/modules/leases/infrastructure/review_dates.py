"""Shared Lease decision dates for the directory and Home."""

from sqlalchemy import and_, case, exists, func, select

from app.modules.leases.infrastructure.sqlalchemy_models import (
    LeaseCommandOperationModel,
    LeaseRenewalOptionModel,
    LeaseTerminationCaseModel,
    LeaseTerminationProposalModel,
)


def lease_review_date(lease, periods):
    renewal = LeaseRenewalOptionModel.__table__
    termination = LeaseTerminationCaseModel.__table__
    proposal = LeaseTerminationProposalModel.__table__
    successor = lease.alias("renewal_review_successor")
    operations = LeaseCommandOperationModel.__table__
    prior_period = periods.alias("renewal_review_prior_period")
    next_period = periods.alias("renewal_review_next_period")
    related = successor.join(operations, operations.c.lease_id == successor.c.id)
    lineage = and_(
        successor.c.space_id == lease.c.space_id,
        operations.c.action == "create",
        func.json_extract(operations.c.request_json, "$.payload.predecessor_lease_id")
        == lease.c.id,
        func.json_extract(operations.c.request_json, "$.payload.renewal_option_id").is_not(None),
    )
    continuous = exists(
        select(1)
        .select_from(
            related.join(prior_period, prior_period.c.source_id == lease.c.id).join(
                next_period, next_period.c.source_id == successor.c.id
            )
        )
        .where(
            lineage,
            lease.c.actual_move_out_on.is_(None),
            successor.c.status.in_(("executed", "ended", "terminated")),
            prior_period.c.space_id == lease.c.space_id,
            next_period.c.space_id == lease.c.space_id,
            prior_period.c.record_state == "valid",
            next_period.c.record_state == "valid",
            prior_period.c.source_kind == "lease",
            next_period.c.source_kind == "lease",
            prior_period.c.occupancy_status == "occupied",
            next_period.c.occupancy_status == "occupied",
            prior_period.c.ends_on == next_period.c.starts_on,
            next_period.c.starts_on == successor.c.occupancy_starts_on,
        )
        .correlate(lease)
    )
    draft_start = (
        select(func.min(successor.c.occupancy_starts_on))
        .select_from(related)
        .where(lineage, successor.c.status == "draft")
        .correlate(lease)
        .scalar_subquery()
    )
    notice_due, response_due, exercised_start = [
        select(func.min(column))
        .where(renewal.c.lease_id == lease.c.id, renewal.c.status == status)
        .correlate(lease)
        .scalar_subquery()
        for column, status in (
            (renewal.c.notice_due_on, "open"),
            (renewal.c.response_due_on, "open"),
            (renewal.c.proposed_starts_on, "exercised"),
        )
    ]
    missing = "9999-12-31"
    successor_due = func.min(
        func.coalesce(lease.c.contract_ends_on, missing),
        func.coalesce(draft_start, exercised_start),
    )
    termination_due = (
        select(func.min(proposal.c.response_due_on))
        .join(termination, proposal.c.termination_case_id == termination.c.id)
        .where(
            termination.c.lease_id == lease.c.id,
            termination.c.status.in_(("proposed", "accepted")),
            proposal.c.status == "open",
        )
        .correlate(lease)
        .scalar_subquery()
    )
    accepted_move_out = (
        select(func.min(termination.c.expected_move_out_on))
        .where(
            termination.c.lease_id == lease.c.id,
            termination.c.status == "accepted",
            lease.c.status == "executed",
        )
        .correlate(lease)
        .scalar_subquery()
    )
    first = func.min(
        func.coalesce(
            case(
                (
                    ~continuous,
                    func.min(
                        func.coalesce(lease.c.contract_ends_on, missing),
                        func.coalesce(notice_due, missing),
                        func.coalesce(response_due, missing),
                        func.coalesce(successor_due, missing),
                    ),
                )
            ),
            missing,
        ),
        func.coalesce(termination_due, missing),
        func.coalesce(accepted_move_out, missing),
    )
    return (
        func.nullif(first, missing),
        case(
            (first == termination_due, "Termination response due"),
            (first == accepted_move_out, "Review scheduled move-out"),
            (~continuous & (first == notice_due), "Renewal notice due"),
            (~continuous & (first == response_due), "Renewal response due"),
            (
                ~continuous & draft_start.is_not(None) & (first == successor_due),
                "Review renewal draft",
            ),
            (~continuous & (first == successor_due), "Create renewal draft"),
            else_="Lease ending",
        ),
    )
