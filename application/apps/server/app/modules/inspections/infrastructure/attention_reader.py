"""Inspection attention SQL facts for Needs action and Upcoming Home queues."""

from datetime import UTC, date, datetime, time, timedelta
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, literal, or_, select

from app.modules.inspections.infrastructure.command_models import InspectionCommandOperationModel
from app.modules.inspections.infrastructure.sqlalchemy_models import ConditionReportModel
from app.modules.leases.application.location_ports import LeaseLocationRelation
from app.platform.attention_reads import (
    AttentionDate,
    AttentionFact,
    AttentionKey,
    AttentionPage,
    AttentionReasonFact,
    AttentionWindow,
)


def _inspection_work_id(lease_id: str, kind: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"epm:inspection-work:{lease_id}:{kind}")


def _local_day(zone: str, captured: str) -> str:
    return datetime.fromisoformat(captured).astimezone(ZoneInfo(zone)).date().isoformat()


def _offset_day(zone: str, captured: str, days: int) -> str:
    return (date.fromisoformat(_local_day(zone, captured)) + timedelta(days=days)).isoformat()


def _boundary(zone: str, day: str) -> str:
    return (
        datetime.combine(date.fromisoformat(day), time.min, ZoneInfo(zone))
        .astimezone(UTC)
        .isoformat()
    )


def _title(kind: str, action: str) -> str:
    if action == "review":
        return "Review move-out condition comparison"
    label = "Pre-move-in inspection" if kind == "pre_move_in" else "Post-move-out inspection"
    if action == "correct":
        return f"Continue {label.lower()} correction"
    if action == "await_move_out":
        return f"{label} draft awaiting move-out"
    if action == "continue":
        return f"Continue {label.lower()}"
    return label


def _reason_code(row) -> tuple[str, str]:
    if row["collection"] == "upcoming":
        return "scheduled", "future"
    if row["work_action"] == "review":
        return "inspection_review", "review"
    if row["work_action"] in ("continue", "correct", "await_move_out"):
        return "inspection_draft", "review"
    due_on = row["due_on"]
    local_day = row["local_day"]
    if due_on and due_on < local_day:
        return "overdue", "overdue"
    if due_on and due_on == local_day:
        return "due_today", "today"
    return "inspection_due", "review"


def _fact(row) -> AttentionFact:
    due_on = row["due_on"]
    due = AttentionDate(row["time_zone"], on=date.fromisoformat(due_on)) if due_on else None
    code, priority = _reason_code(row)
    work_id = UUID(row["work_id"])
    return AttentionFact(
        AttentionKey(
            row["sort_priority"],
            datetime.fromisoformat(row["sort_at"]),
            "inspection",
            str(work_id),
        ),
        str(row["source_revision"]),
        row["work_action"],
        _title(row["work_kind"], row["work_action"]),
        (AttentionReasonFact(code, priority, "inspection", work_id, due),),
        property_id=UUID(row["property_id"]),
        space_id=UUID(row["space_id"]),
        time_zone=row["time_zone"],
        property_archived=row["property_state"] == "archived",
        source_deadline=due,
        lease_id=UUID(row["lease_id"]),
        report_id=UUID(row["report_id"]) if row["report_id"] else None,
        inspection_kind=row["work_kind"],
        inspection_action=row["work_action"],
    )


class SQLiteInspectionAttentionReader:
    def __init__(self, locations: LeaseLocationRelation):
        self.locations = locations

    def facts(self, connection, window: AttentionWindow):
        if window.source_kind not in (None, "inspection") or window.collection not in (
            "needs_action",
            "upcoming",
        ):
            raise ValueError("Inspection attention requires its source and a supported collection.")
        database = connection.connection.driver_connection
        database.create_function("inspection_attention_day", 2, _local_day, deterministic=True)
        database.create_function("inspection_attention_offset", 3, _offset_day, deterministic=True)
        database.create_function("inspection_attention_boundary", 2, _boundary, deterministic=True)
        database.create_function(
            "inspection_attention_work_id",
            2,
            lambda lease_id, kind: str(_inspection_work_id(lease_id, kind)),
            deterministic=True,
        )

        lease = self.locations.locations()
        report = ConditionReportModel.__table__
        commands = InspectionCommandOperationModel.__table__

        def report_id(kind: str, status: str):
            return (
                select(report.c.id)
                .where(
                    report.c.lease_id == lease.c.lease_id,
                    report.c.report_kind == kind,
                    report.c.status == status,
                )
                .order_by(report.c.created_at.desc(), report.c.id)
                .limit(1)
                .correlate(lease)
                .scalar_subquery()
            )

        def report_updated(report_col):
            return (
                select(report.c.updated_at)
                .where(report.c.id == report_col)
                .limit(1)
                .correlate(lease)
                .scalar_subquery()
            )

        local_day = func.inspection_attention_day(lease.c.time_zone, window.as_of.isoformat())
        horizon_day = func.inspection_attention_offset(
            lease.c.time_zone, window.as_of.isoformat(), window.horizon_days
        )
        next_day_boundary = func.inspection_attention_boundary(
            lease.c.time_zone,
            func.inspection_attention_offset(lease.c.time_zone, window.as_of.isoformat(), 1),
        )

        pre_final = report_id("pre_move_in", "finalized")
        post_final = report_id("post_move_out", "finalized")
        pre_draft = report_id("pre_move_in", "draft")
        post_draft = report_id("post_move_out", "draft")

        def base_query(kind: str, action, draft_col, due_col, ranking):
            collection_col, priority_col = ranking
            effective_due = func.coalesce(due_col, local_day)
            query = (
                select(
                    func.inspection_attention_work_id(lease.c.lease_id, literal(kind)).label(
                        "work_id"
                    ),
                    lease.c.lease_id.label("lease_id"),
                    lease.c.property_id.label("property_id"),
                    lease.c.space_id.label("space_id"),
                    lease.c.property_state.label("property_state"),
                    lease.c.time_zone.label("time_zone"),
                    literal(kind).label("work_kind"),
                    action.label("work_action"),
                    draft_col.label("report_id"),
                    due_col.label("due_on"),
                    local_day.label("local_day"),
                    func.coalesce(report_updated(draft_col), due_col, local_day).label(
                        "source_revision"
                    ),
                    collection_col.label("collection"),
                    priority_col.label("sort_priority"),
                    func.inspection_attention_boundary(lease.c.time_zone, effective_due).label(
                        "sort_at"
                    ),
                    next_day_boundary.label("next_transition"),
                )
                .select_from(lease)
                .where(
                    lease.c.lease_status.in_(("executed", "ended", "terminated")),
                    lease.c.property_state == "active",
                )
            )
            if window.property_id is not None:
                query = query.where(lease.c.property_id == str(window.property_id))
            return query

        # 1. Pre-move-in inspection work (needs_action if draft or due/overdue; upcoming if within horizon)
        pre_action = case(
            (and_(pre_draft.is_not(None), pre_final.is_not(None)), "correct"),
            (pre_draft.is_not(None), "continue"),
            else_="start",
        )
        pre_needs_action = or_(
            pre_draft.is_not(None),
            and_(
                pre_final.is_(None),
                lease.c.lease_status == "executed",
                lease.c.occupancy_starts_on <= local_day,
            ),
        )
        pre_upcoming = and_(
            pre_draft.is_(None),
            pre_final.is_(None),
            lease.c.lease_status == "executed",
            lease.c.occupancy_starts_on > local_day,
            lease.c.occupancy_starts_on <= horizon_day,
        )
        pre_collection = case(
            (pre_needs_action, "needs_action"),
            (pre_upcoming, "upcoming"),
        )
        pre_priority = case(
            (
                and_(
                    pre_needs_action,
                    pre_draft.is_(None),
                    lease.c.occupancy_starts_on < local_day,
                ),
                1,
            ),
            (
                and_(
                    pre_needs_action,
                    pre_draft.is_(None),
                    lease.c.occupancy_starts_on == local_day,
                ),
                2,
            ),
            (pre_needs_action, 3),
            else_=0,
        )
        pre_query = base_query(
            "pre_move_in",
            pre_action,
            pre_draft,
            lease.c.occupancy_starts_on,
            (
                pre_collection,
                pre_priority,
            ),
        ).where(or_(pre_needs_action, pre_upcoming))

        # 2. Post-move-out inspection work
        post_action = case(
            (and_(post_draft.is_not(None), post_final.is_not(None)), "correct"),
            (and_(post_draft.is_not(None), lease.c.actual_move_out_on.is_(None)), "await_move_out"),
            (post_draft.is_not(None), "continue"),
            else_="start",
        )
        post_needs_action = or_(
            post_draft.is_not(None),
            and_(post_final.is_(None), lease.c.actual_move_out_on.is_not(None)),
        )
        post_priority = case(
            (
                and_(
                    post_draft.is_(None),
                    lease.c.actual_move_out_on.is_not(None),
                    lease.c.actual_move_out_on < local_day,
                ),
                1,
            ),
            (
                and_(
                    post_draft.is_(None),
                    lease.c.actual_move_out_on == local_day,
                ),
                2,
            ),
            else_=3,
        )
        post_query = base_query(
            "post_move_out",
            post_action,
            post_draft,
            lease.c.actual_move_out_on,
            (
                literal("needs_action"),
                post_priority,
            ),
        ).where(post_needs_action)

        # 3. Move-out condition comparison review
        last_result = (
            select(commands.c.result_json)
            .where(
                commands.c.lease_id == lease.c.lease_id,
                commands.c.action == "comparison.review",
            )
            .order_by(commands.c.revision.desc())
            .limit(1)
            .correlate(lease)
            .scalar_subquery()
        )
        reviewed = func.coalesce(
            and_(
                func.json_extract(last_result, "$.reportPair[0]") == pre_final,
                func.json_extract(last_result, "$.reportPair[1]") == post_final,
            ),
            False,
        )
        review_query = base_query(
            "comparison",
            literal("review"),
            literal(None),
            lease.c.actual_move_out_on,
            (
                literal("needs_action"),
                literal(3),
            ),
        ).where(pre_final.is_not(None), post_final.is_not(None), ~reviewed)

        return pre_query.union_all(post_query, review_query).subquery("inspection_attention_facts")

    def attention(self, connection, window: AttentionWindow):
        facts = self.facts(connection, window)
        f = facts.c
        matching = f.collection == window.collection
        statement = select(facts).where(matching)
        if window.after is not None:
            key = window.after
            statement = statement.where(
                or_(
                    f.sort_priority > key.priority,
                    and_(f.sort_priority == key.priority, f.sort_at > key.at.isoformat()),
                    and_(
                        f.sort_priority == key.priority,
                        f.sort_at == key.at.isoformat(),
                        literal("inspection") > key.source_kind,
                    ),
                    and_(
                        f.sort_priority == key.priority,
                        f.sort_at == key.at.isoformat(),
                        literal("inspection") == key.source_kind,
                        f.work_id > key.source_id,
                    ),
                )
            )
        rows = (
            connection.execute(
                statement.order_by(f.sort_priority, f.sort_at, f.work_id).limit(window.limit + 1)
            )
            .mappings()
            .all()
        )
        fact_rows = tuple(_fact(row) for row in rows)
        priority_totals: dict[str, int] = {}
        reason_totals: dict[str, int] = {}
        next_transition: str | None = None

        if window.after is None and len(rows) <= window.limit:
            total = len(rows)
            next_transition = _count_page(rows, priority_totals, reason_totals)
        else:
            is_overdue = and_(f.due_on.is_not(None), f.due_on < f.local_day)
            is_today = and_(f.due_on.is_not(None), f.due_on == f.local_day)
            grouped = (
                connection.execute(
                    select(
                        f.collection,
                        f.work_action,
                        is_overdue.label("is_overdue"),
                        is_today.label("is_today"),
                        func.count().label("cnt"),
                        func.min(f.next_transition).label("next_transition"),
                    )
                    .select_from(facts)
                    .group_by(f.collection, f.work_action, is_overdue, is_today)
                )
                .mappings()
                .all()
            )
            total = 0
            for g in grouped:
                if g["next_transition"] is not None and (
                    next_transition is None or g["next_transition"] < next_transition
                ):
                    next_transition = g["next_transition"]
                if g["collection"] != window.collection:
                    continue
                cnt = int(g["cnt"])
                total += cnt
                code, priority = _group_reason(g)
                priority_totals[priority] = priority_totals.get(priority, 0) + cnt
                reason_totals[code] = reason_totals.get(code, 0) + cnt

        result = AttentionPage(
            total,
            fact_rows,
            datetime.fromisoformat(next_transition) if next_transition else None,
            tuple(priority_totals.items()),
            tuple(reason_totals.items()),
        )
        result.validate_window(window)
        return result


def _group_reason(g):
    if g["collection"] == "upcoming":
        code, priority = "scheduled", "future"
    elif g["work_action"] == "review":
        code, priority = "inspection_review", "review"
    elif g["work_action"] in ("continue", "correct", "await_move_out"):
        code, priority = "inspection_draft", "review"
    elif g["is_overdue"]:
        code, priority = "overdue", "overdue"
    elif g["is_today"]:
        code, priority = "due_today", "today"
    else:
        code, priority = "inspection_due", "review"
    return code, priority


def _count_page(rows, priority_totals, reason_totals):
    next_transition = None
    for row in rows:
        if row["next_transition"] is not None and (
            next_transition is None or row["next_transition"] < next_transition
        ):
            next_transition = row["next_transition"]
        code, priority = _reason_code(row)
        priority_totals[priority] = priority_totals.get(priority, 0) + 1
        reason_totals[code] = reason_totals.get(code, 0) + 1
    return next_transition
