"""Set-based relevant lease context, capped at two rows per selected Space."""

from collections import defaultdict
from sqlalchemy import case, column, exists, func, literal, or_, select, table
from app.platform.sql_coverage import json_fields, register_json_function
from app.modules.leases.infrastructure.sqlalchemy_models import LeaseModel, LeaseTermModel
from app.platform.coverage import bounded_subjects

_COVERAGE_LEASE_STATES = ("executed", "ended", "terminated")

_occupancy = table(
    "space_occupancy_periods",
    column("space_id"),
    column("source_kind"),
    column("source_id"),
    column("record_state"),
    column("occupancy_status"),
    column("starts_on"),
    column("ends_on"),
)


def _occupancy_rank(lease, on):
    is_current_occ = exists(
        select(1).where(
            _occupancy.c.space_id == lease.c.space_id,
            _occupancy.c.source_kind == "lease",
            _occupancy.c.source_id == lease.c.id,
            _occupancy.c.record_state == "valid",
            _occupancy.c.occupancy_status == "occupied",
            _occupancy.c.starts_on <= on,
            or_(_occupancy.c.ends_on.is_(None), _occupancy.c.ends_on > on),
        )
    )
    is_open_or_future_occ = exists(
        select(1).where(
            _occupancy.c.space_id == lease.c.space_id,
            _occupancy.c.source_kind == "lease",
            _occupancy.c.source_id == lease.c.id,
            _occupancy.c.record_state == "valid",
            _occupancy.c.occupancy_status == "occupied",
            or_(_occupancy.c.ends_on.is_(None), _occupancy.c.ends_on > on),
        )
    )
    return case(
        ((lease.c.status == "executed") & is_current_occ, 0),
        ((lease.c.status == "executed") & is_open_or_future_occ, 1),
        (lease.c.status == "executed", 2),
        else_=3,
    )


class SQLiteLeaseCoverageReader:
    def scoped_lease_ids(self, locations):
        lease = LeaseModel.__table__
        return (
            select(lease.c.id)
            .join(
                locations,
                (locations.c.subject_kind == "space") & (locations.c.id == lease.c.space_id),
            )
            .where(lease.c.status.in_(_COVERAGE_LEASE_STATES))
        )

    def context_relation(self, connection, locations):
        register_json_function(connection, "coverage_lease_context", 1, _context)
        lease, term = LeaseModel.__table__, LeaseTermModel.__table__
        on = locations.c.local_date
        ranked_terms = (
            select(
                term.c.lease_id,
                term.c.id.label("term_id"),
                term.c.base_rent_minor,
                term.c.currency_code,
                term.c.payment_frequency,
                term.c.payment_due_day,
                term.c.agreed_security_deposit_minor,
                term.c.effective_on,
                term.c.ends_on,
                func.row_number()
                .over(
                    partition_by=term.c.lease_id,
                    order_by=(
                        case((term.c.effective_on <= on, 0), else_=1),
                        case((term.c.effective_on <= on, term.c.effective_on)).desc(),
                        term.c.effective_on,
                        term.c.id,
                    ),
                )
                .label("term_position"),
            )
            .select_from(
                term.join(lease, lease.c.id == term.c.lease_id).join(
                    locations,
                    (locations.c.subject_kind == "space") & (locations.c.id == lease.c.space_id),
                )
            )
            .where(lease.c.status.in_(_COVERAGE_LEASE_STATES))
            .cte("coverage_ranked_lease_terms")
        )
        latest_terms = select(ranked_terms).where(ranked_terms.c.term_position == 1).subquery()
        occ_rank = _occupancy_rank(lease, on)
        ranked = (
            select(
                lease.c.space_id,
                lease.c.id.label("lease_id"),
                lease.c.status,
                lease.c.actual_move_out_on,
                latest_terms.c.term_id,
                latest_terms.c.base_rent_minor,
                latest_terms.c.currency_code,
                latest_terms.c.payment_frequency,
                latest_terms.c.payment_due_day,
                latest_terms.c.agreed_security_deposit_minor,
                latest_terms.c.effective_on,
                latest_terms.c.ends_on,
                occ_rank.label("occ_rank"),
                func.row_number()
                .over(
                    partition_by=lease.c.space_id,
                    order_by=(
                        occ_rank,
                        lease.c.occupancy_starts_on.desc(),
                        lease.c.id,
                    ),
                )
                .label("position"),
            )
            .select_from(
                lease.join(
                    locations,
                    (locations.c.subject_kind == "space") & (locations.c.id == lease.c.space_id),
                ).outerjoin(latest_terms, latest_terms.c.lease_id == lease.c.id)
            )
            .where(lease.c.status.in_(_COVERAGE_LEASE_STATES))
            .cte("coverage_ranked_leases")
        )
        names = tuple(name for name in ranked.c.keys() if name not in ("space_id",))
        grouped = (
            select(
                ranked.c.space_id,
                func.json_group_array(func.json(json_fields(ranked.c, names))).label("rows"),
            )
            .where(ranked.c.position <= 2)
            .group_by(ranked.c.space_id)
            .subquery()
        )
        return (
            select(
                locations,
                func.coverage_lease_context(func.coalesce(grouped.c.rows, literal("[]"))).label(
                    "lease_context"
                ),
            )
            .select_from(locations.outerjoin(grouped, grouped.c.space_id == locations.c.id))
            .cte("coverage_lease_locations")
        )

    def relevant_context(self, connection, space_id, on):
        return self.relevant_contexts(connection, {space_id: on}).get(space_id)

    def relevant_contexts(self, connection, dates):
        bounded_subjects(dates)
        if not dates:
            return {}
        lease, term = LeaseModel.__table__, LeaseTermModel.__table__
        on = case(dates, value=lease.c.space_id)
        ranked_terms = (
            select(
                term.c.lease_id,
                term.c.id.label("term_id"),
                term.c.base_rent_minor,
                term.c.currency_code,
                term.c.payment_frequency,
                term.c.payment_due_day,
                term.c.agreed_security_deposit_minor,
                term.c.effective_on,
                term.c.ends_on,
                func.row_number()
                .over(
                    partition_by=term.c.lease_id,
                    order_by=(
                        case((term.c.effective_on <= on, 0), else_=1),
                        case((term.c.effective_on <= on, term.c.effective_on)).desc(),
                        term.c.effective_on,
                        term.c.id,
                    ),
                )
                .label("term_position"),
            )
            .select_from(term.join(lease, lease.c.id == term.c.lease_id))
            .where(lease.c.space_id.in_(dates), lease.c.status.in_(_COVERAGE_LEASE_STATES))
            .subquery()
        )
        latest_terms = select(ranked_terms).where(ranked_terms.c.term_position == 1).subquery()
        occ_rank = _occupancy_rank(lease, on)
        ranked = (
            select(
                lease.c.space_id,
                lease.c.id.label("lease_id"),
                lease.c.status,
                lease.c.actual_move_out_on,
                latest_terms.c.term_id,
                latest_terms.c.base_rent_minor,
                latest_terms.c.currency_code,
                latest_terms.c.payment_frequency,
                latest_terms.c.payment_due_day,
                latest_terms.c.agreed_security_deposit_minor,
                latest_terms.c.effective_on,
                latest_terms.c.ends_on,
                occ_rank.label("occ_rank"),
                func.row_number()
                .over(
                    partition_by=lease.c.space_id,
                    order_by=(
                        occ_rank,
                        lease.c.occupancy_starts_on.desc(),
                        lease.c.id,
                    ),
                )
                .label("position"),
            )
            .select_from(lease.outerjoin(latest_terms, latest_terms.c.lease_id == lease.c.id))
            .where(lease.c.space_id.in_(dates), lease.c.status.in_(_COVERAGE_LEASE_STATES))
            .subquery()
        )
        grouped = defaultdict(list)
        for row in connection.execute(
            select(ranked)
            .where(ranked.c.position <= 2)
            .order_by(ranked.c.space_id, ranked.c.position)
        ).mappings():
            grouped[row["space_id"]].append(
                {key: value for key, value in row.items() if key not in ("space_id", "position")}
            )
        return {
            key: {
                **{k: v for k, v in rows[0].items() if k != "occ_rank"},
                "ambiguous": len(rows) == 2
                and rows[0]["status"] == rows[1]["status"] == "executed"
                and rows[0]["occ_rank"] == rows[1]["occ_rank"],
            }
            for key, rows in grouped.items()
        }


def _context(rows):
    if not rows:
        return None
    rows.sort(key=lambda row: row["position"])
    result = {key: value for key, value in rows[0].items() if key not in ("position", "occ_rank")}
    return {
        **result,
        "ambiguous": (
            len(rows) == 2
            and rows[0]["status"] == rows[1]["status"] == "executed"
            and rows[0].get("occ_rank") == rows[1].get("occ_rank")
        ),
    }
