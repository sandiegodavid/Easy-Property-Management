"""SQLite inspection facts for caller-owned transactions."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select

from app.modules.inspections.infrastructure.sqlalchemy_models import (
    ConditionAreaModel,
    ConditionComparisonModel,
    ConditionObservationModel,
    ConditionReportModel,
)


class SQLiteInspectionContextReader:
    def finalized_report_kinds(self, connection: Any, lease_id: str) -> set[str]:
        return set(
            connection.execute(
                select(ConditionReportModel.report_kind).where(
                    ConditionReportModel.lease_id == lease_id,
                    ConditionReportModel.status == "finalized",
                )
            ).scalars()
        )

    def finalized_report_kinds_by_lease(
        self, connection: Any, lease_ids: list[str] | set[str] | tuple[str, ...]
    ) -> dict[str, set[str]]:
        ids = list(dict.fromkeys(lease_ids))
        result: dict[str, set[str]] = {lid: set() for lid in ids}
        if not ids:
            return result
        rows = connection.execute(
            select(ConditionReportModel.lease_id, ConditionReportModel.report_kind).where(
                ConditionReportModel.lease_id.in_(ids),
                ConditionReportModel.status == "finalized",
            )
        ).all()
        for lid, kind in rows:
            result.setdefault(lid, set()).add(kind)
        return result

    def comparison_context(
        self, connection: Any, comparison_id: str
    ) -> Mapping[str, object] | None:
        return self.comparison_contexts(connection, [comparison_id]).get(comparison_id)

    def comparison_contexts(self, connection: Any, comparison_ids: list[str]):
        if not comparison_ids:
            return {}
        reports = ConditionReportModel.__table__
        pre = reports.alias("pre_condition_report")
        post = reports.alias("post_condition_report")
        comparison = ConditionComparisonModel.__table__
        rows = connection.execute(
            select(
                comparison.c.id,
                comparison.c.lease_id,
                comparison.c.comparison_state,
                comparison.c.superseded_at,
                pre.c.status.label("pre_status"),
                post.c.status.label("post_status"),
            )
            .join(pre, comparison.c.pre_report_id == pre.c.id)
            .join(post, comparison.c.post_report_id == post.c.id)
            .where(comparison.c.id.in_(comparison_ids))
        ).mappings()
        return {row["id"]: row for row in rows}

    def observation_context(
        self, connection: Any, observation_id: str
    ) -> Mapping[str, object] | None:
        return self.observation_contexts(connection, [observation_id]).get(observation_id)

    def observation_contexts(self, connection: Any, observation_ids: list[str]):
        if not observation_ids:
            return {}
        rows = connection.execute(
            select(
                ConditionObservationModel.id,
                ConditionReportModel.lease_id,
                ConditionReportModel.space_id,
                ConditionReportModel.id.label("report_id"),
                ConditionReportModel.status,
                ConditionObservationModel.condition_state,
            )
            .join(
                ConditionAreaModel,
                ConditionObservationModel.condition_area_id == ConditionAreaModel.id,
            )
            .join(
                ConditionReportModel,
                ConditionAreaModel.condition_report_id == ConditionReportModel.id,
            )
            .where(ConditionObservationModel.id.in_(observation_ids))
        ).mappings()
        return {row["id"]: row for row in rows}
