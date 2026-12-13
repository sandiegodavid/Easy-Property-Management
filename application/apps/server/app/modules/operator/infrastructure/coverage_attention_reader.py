"""Portfolio-wide coverage classification before counts, continuation and LIMIT."""

import json
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, func, literal, union_all, case, and_, or_, literal_column

from app.modules.operator.application.coverage_sources import CoverageSources
from app.modules.operator.application.coverage_models import coverage_view
from app.modules.operator.infrastructure.sqlalchemy_models import OperatorCoverageReviewModel
from app.modules.portfolio.application.coverage_ports import CoverageLocation
from app.platform.context_reads import ReadPage
from app.platform.coverage import (
    COVERAGE_PREVIEW_LIMIT,
    CoverageSubject,
    CoverageFacts,
    CoverageResolution,
)
from app.platform.attention_reads import (
    AttentionFact,
    AttentionKey,
    AttentionPage,
    AttentionReasonFact,
)
from app.platform.sql_coverage import register_json_function, json_fields


class SQLiteCoverageAttentionReader:
    def __init__(self, sources: CoverageSources):
        self.sources = sources

    def facts(self, connection, window):
        return self._facts(connection, as_of=window.as_of, property_id=window.property_id)

    def _facts(
        self, connection, *, as_of, property_id=None, property_ids=None, include_history=False
    ):
        locations = self.sources.portfolio.portfolio_facts(
            connection,
            as_of=as_of,
            property_id=property_id,
            property_ids=property_ids,
            include_history=include_history,
        )
        contexts = self.sources.leases.context_relation(connection, locations)
        # The audit union needs only the lease IDs in scope. Feeding the ranked
        # context into each branch exceeds SQLite's subquery depth.
        financial = self.sources.finance.fact_relation(
            connection, contexts, self.sources.leases.scoped_lease_ids(locations)
        )
        properties = select(locations.c.property_id).distinct().cte("coverage_property_ids")
        maintenance = self.sources.maintenance.revision_relation(connection, properties)
        reviews = OperatorCoverageReviewModel.__table__
        ranked = (
            select(
                reviews,
                func.row_number()
                .over(
                    partition_by=(reviews.c.subject_kind, reviews.c.subject_id, reviews.c.area),
                    order_by=literal_column("operator_coverage_reviews.rowid").desc(),
                )
                .label("position"),
            )
            .select_from(
                reviews.join(
                    locations,
                    and_(
                        reviews.c.subject_kind == locations.c.subject_kind,
                        reviews.c.subject_id == locations.c.id,
                    ),
                )
            )
            .subquery()
        )
        latest = select(ranked).where(ranked.c.position == 1).subquery()
        register_json_function(connection, "coverage_review_projection", 8, _projection)
        # Expand the five areas from a tiny relation, rather than nesting the
        # entire source graph beneath five compound-select branches.
        areas = union_all(
            *(
                select(
                    literal(area).label("area"),
                    literal("property" if area == "maintenance" else "space").label("subject_kind"),
                )
                for area in ("maintenance", "occupancy", "lease", "rent", "deposit")
            )
        ).cte("coverage_areas")
        review = case(
            (
                latest.c.id.is_not(None),
                json_fields(latest.c, ("evidence_revision", "next_review_on", "created_at")),
            )
        )
        source = (
            financial.join(areas, areas.c.subject_kind == financial.c.subject_kind)
            .outerjoin(maintenance, maintenance.c.property_id == financial.c.property_id)
            .outerjoin(
                latest,
                and_(
                    latest.c.subject_kind == financial.c.subject_kind,
                    latest.c.subject_id == financial.c.id,
                    latest.c.area == areas.c.area,
                ),
            )
        )
        view = func.coverage_review_projection(
            func.json_quote(areas.c.area),
            financial.c.location,
            financial.c.lease_context,
            financial.c.finance_facts,
            maintenance.c.revision,
            review,
            func.json_quote(as_of.isoformat()),
            func.json_quote(financial.c.id),
        )
        views = (
            select(
                financial.c.id,
                financial.c.subject_kind,
                financial.c.property_id,
                financial.c.property_state,
                financial.c.title,
                financial.c.time_zone,
                financial.c.next_transition,
                areas.c.area,
                view.label("view"),
            )
            .select_from(source)
            .cte("portfolio_coverage_views")
            .prefix_with("MATERIALIZED", dialect="sqlite")
        )
        return select(
            views,
            func.json_extract(views.c.view, "$.state").label("state"),
            func.json_extract(views.c.view, "$.applicability").label("applicability"),
            case(
                (func.json_extract(views.c.view, "$.state") == "missing_required_information", 0),
                else_=1,
            ).label("priority"),
            (
                views.c.property_id
                + literal(":")
                + views.c.subject_kind
                + literal(":")
                + views.c.id
                + literal(":")
                + views.c.area
            ).label("identity"),
        ).cte("classified_coverage")

    def previews_for_groups(self, connection, groups, *, as_of, include_history):
        # Keep the membership relation out of the deeply nested coverage source graph.
        property_ids = connection.scalars(select(groups.c.property_id).distinct()).all()
        groups = select(groups).cte("review_preview_groups")
        facts = self._facts(
            connection,
            as_of=as_of,
            property_ids=property_ids,
            include_history=include_history,
        )
        f = facts.c
        ranked = (
            select(
                groups.c.group_id,
                groups.c.property_name,
                f.property_id,
                f.title,
                f.view,
                func.count().over(partition_by=groups.c.group_id).label("total"),
                func.row_number()
                .over(
                    partition_by=groups.c.group_id,
                    order_by=(
                        f.priority,
                        func.unicode_casefold(groups.c.property_name),
                        func.unicode_casefold(f.title),
                        f.identity,
                    ),
                )
                .label("position"),
            )
            .select_from(facts)
            .join(groups, groups.c.property_id == f.property_id)
            .where(
                f.area != "maintenance",
                f.state.in_(("missing_required_information", "needs_review")),
            )
            .subquery()
        )
        rows = connection.execute(
            select(ranked)
            .where(ranked.c.position <= COVERAGE_PREVIEW_LIMIT)
            .order_by(ranked.c.group_id, ranked.c.position)
        ).mappings()
        result = {}
        for row in rows:
            total, items = result.setdefault(row["group_id"], (row["total"], []))
            items.append(
                {
                    **json.loads(row["view"]),
                    "subjectName": row["title"],
                    "propertyId": row["property_id"],
                    "propertyName": row["property_name"],
                }
            )
        return {key: ReadPage(total, items, None) for key, (total, items) in result.items()}

    def attention(self, connection, window):
        if window.collection != "information_review" or window.source_kind not in (
            None,
            "coverage",
        ):
            return AttentionPage(0, ())
        facts = self.facts(connection, window)
        f = facts.c
        matching = f.state.in_(("missing_required_information", "needs_review"))
        counts = (
            connection.execute(
                select(
                    func.count().filter(matching).label("total"),
                    func.count().filter(f.applicability == "applicable").label("applicable"),
                    func.count()
                    .filter(f.applicability == "not_applicable")
                    .label("not_applicable"),
                    func.count().filter(f.state == "missing_required_information").label("missing"),
                    func.count().filter(f.state == "needs_review").label("review"),
                    func.min(f.next_transition).label("next_transition"),
                ).select_from(facts)
            )
            .mappings()
            .one()
        )
        statement = select(facts).where(matching)
        if window.after is not None:
            key = window.after
            statement = statement.where(
                or_(
                    f.priority > key.priority,
                    and_(
                        f.priority == key.priority,
                        literal(window.as_of.isoformat()) > key.at.isoformat(),
                    ),
                    and_(
                        f.priority == key.priority,
                        literal(window.as_of.isoformat()) == key.at.isoformat(),
                        literal("coverage") > key.source_kind,
                    ),
                    and_(
                        f.priority == key.priority,
                        literal(window.as_of.isoformat()) == key.at.isoformat(),
                        literal("coverage") == key.source_kind,
                        f.identity > key.source_id,
                    ),
                )
            )
        rows = connection.execute(
            statement.order_by(f.priority, f.identity).limit(window.limit + 1)
        ).mappings()
        candidates = tuple(_fact(row, window) for row in rows)
        page = AttentionPage(
            counts["total"],
            candidates,
            datetime.fromisoformat(counts["next_transition"])
            if counts["next_transition"]
            else None,
            reason_counts=(
                ("missing_required", counts["missing"]),
                ("needs_review", counts["review"]),
            ),
            applicable_count=counts["applicable"],
            not_applicable_count=counts["not_applicable"],
        )
        page.validate_window(window)
        return page


def _projection(*args):
    area, location, lease, finance, maintenance, review, captured, subject_id = args
    location = CoverageLocation(**location)
    facts = CoverageSources.derive(area, location, lease, {location.property_id: maintenance})
    if facts is None:
        facts = CoverageFacts(**finance[area])
    subject = CoverageSubject("property" if area == "maintenance" else "space", subject_id)
    return coverage_view(subject, facts, review, datetime.fromisoformat(captured))


def _fact(row, window):
    view = json.loads(row["view"])
    subject = UUID(row["id"])
    target = CoverageResolution(row["subject_kind"], subject, row["area"])
    return AttentionFact(
        key=AttentionKey(row["priority"], window.as_of, "coverage", row["identity"]),
        source_revision=view["evidenceRevision"],
        status=view["state"],
        title=row["title"][:500],
        reasons=(
            AttentionReasonFact(
                "missing_required" if row["priority"] == 0 else "needs_review",
                "information",
                "coverage",
                subject,
            ),
        ),
        property_id=UUID(row["property_id"]),
        space_id=subject if row["subject_kind"] == "space" else None,
        time_zone=row["time_zone"],
        property_archived=row["property_state"] == "archived",
        subject_kind=row["subject_kind"],
        coverage_area=row["area"],
        coverage_causes=tuple(view["causes"]),
        coverage_resolution=target,
        recorded_at=datetime.fromisoformat(view["lastManualReviewAt"])
        if view["lastManualReviewAt"]
        else None,
    )
