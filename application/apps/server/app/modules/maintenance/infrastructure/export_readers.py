"""Module-owned DATA-004 CSV export projection readers for Maintenance datasets."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime

from sqlalchemy import bindparam, text

from app.modules.exports.application.ports import (
    DatasetBatch,
    DatasetReaderPort,
    DatasetReadScope,
    SnapshotContext,
)
from app.modules.exports.application.reader_helpers import (
    DEFAULT_ID_CHUNK_SIZE,
    assert_modules_readable,
    chunked_ids,
    local_day_iso,
    parse_as_of_utc,
    yield_byte_bounded_batches,
)
from app.modules.exports.domain.formatting import (
    ExportSerializationError,
    format_local_datetime_from_utc,
    format_usd_cents,
)


def _issue_refs(batch: Sequence[Mapping[str, object]]) -> dict[str, frozenset[tuple[str, ...]]]:
    return {"maintenance/issues": frozenset((str(item["issue_id"]),) for item in batch)}


def _provider_enrichment_warnings(batch: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
    return tuple(
        "optional_enrichment_unavailable"
        for item in batch
        if item["provider_party_id"] is not None and item["provider_name"] is None
    )


def _quote_status(row: Mapping[str, object], as_of_dt: datetime) -> tuple[str, bool]:
    if row["withdrawn_at"] is not None:
        return "withdrawn", False
    if row["declined_at"] is not None:
        return "declined", False
    valid_through = row["valid_through"]
    if valid_through is not None:
        prop_tz = row["property_time_zone"]
        used_fallback = prop_tz is None
        tz = str(prop_tz) if prop_tz is not None else str(row["reported_time_zone"])
        local_day = local_day_iso(as_of_dt, tz)
        if str(valid_through) < local_day:
            return "expired", used_fallback
        return "active", used_fallback
    return "active", False


def _portfolio_issue_joins(portfolio_blocked: bool) -> tuple[str, str]:
    if portfolio_blocked:
        return "NULL AS property_name, NULL AS space_name", ""
    return (
        "p.display_name AS property_name, s.display_name AS space_name",
        " LEFT JOIN properties p ON p.id = i.property_id LEFT JOIN spaces s ON s.id = i.space_id",
    )


def _parties_join(parties_blocked: bool, fk_col: str, alias: str) -> tuple[str, str]:
    if parties_blocked:
        return f"NULL AS {alias}", ""
    return f"pr.display_name AS {alias}", f" LEFT JOIN parties pr ON pr.id = {fk_col}"


class MaintenanceIssuesExportReader:
    """Streams maintenance/issues in (reported_at_utc, issue_id) order."""

    @property
    def owning_module(self) -> str:
        return "maintenance"

    @staticmethod
    def _enrichment_warnings(batch: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
        warnings: list[str] = []
        for item in batch:
            missing_prop = item["property_name"] is None
            missing_space = item["space_id"] is not None and item["space_name"] is None
            missing_reporter = (
                item["reporter_party_id"] is not None and item["reporter_name"] is None
            )
            if missing_prop or missing_space or missing_reporter:
                warnings.append("optional_enrichment_unavailable")
        return tuple(warnings)

    @staticmethod
    def _project_required_parent(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "issue_id": str(row["id"]),
            "property_id": str(row["property_id"]),
            "property_name": row["property_name"],
            "space_id": row["space_id"],
            "space_name": row["space_name"],
            "inspection_observation_id": None,
            "summary": str(row["summary"]),
            "description": None,
            "category": str(row["category"]),
            "category_detail": None,
            "priority": str(row["priority"]),
            "status": str(row["status"]),
            "reported_at_utc": None,
            "reported_local": None,
            "reported_time_zone": None,
            "reporter_role": None,
            "reporter_kind": None,
            "reporter_party_id": None,
            "reporter_name": None,
            "resolution_summary": None,
            "resolved_at_utc": None,
            "cancelled_at_utc": None,
            "cancellation_reason": None,
        }

    @staticmethod
    def _project_full(row: Mapping[str, object]) -> dict[str, object]:
        reported_at_utc = str(row["reported_at_utc"])
        reported_tz = str(row["reported_timezone"])
        reporter_party_id = row["reporter_party_id"]
        reporter_name = (
            row["reporter_party_name"]
            if reporter_party_id is not None
            else str(row["reporter_display_name_snapshot"])
        )
        return {
            "issue_id": str(row["id"]),
            "property_id": str(row["property_id"]),
            "property_name": row["property_name"],
            "space_id": row["space_id"],
            "space_name": row["space_name"],
            "inspection_observation_id": row["inspection_observation_id"],
            "summary": str(row["summary"]),
            "description": row["description"],
            "category": str(row["category"]),
            "category_detail": row["category_detail"],
            "priority": str(row["priority"]),
            "status": str(row["status"]),
            "reported_at_utc": reported_at_utc,
            "reported_local": format_local_datetime_from_utc(reported_at_utc, reported_tz),
            "reported_time_zone": reported_tz,
            "reporter_role": str(row["reporter_role"]),
            "reporter_kind": str(row["reporter_subject_kind"]),
            "reporter_party_id": reporter_party_id,
            "reporter_name": reporter_name,
            "resolution_summary": row["resolution_summary"],
            "resolved_at_utc": row["resolved_at"],
            "cancelled_at_utc": row["cancelled_at"],
            "cancellation_reason": row["cancellation_reason"],
        }

    @staticmethod
    def _ordered_required_ids(
        connection,
        required_keys: frozenset[tuple[str, ...]],
        *,
        chunk_size: int,
    ) -> list[str]:
        raw_ids = sorted(key[0] for key in required_keys)
        if len(raw_ids) <= chunk_size:
            return raw_ids
        pairs: list[tuple[str, str]] = []
        stmt = text(
            "SELECT reported_at_utc, id FROM maintenance_issues WHERE id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        for chunk in chunked_ids(raw_ids):
            for row in connection.execute(stmt, {"ids": chunk}).all():
                pairs.append((str(row[0]), str(row[1])))
        pairs.sort()
        return [issue_id for _, issue_id in pairs]

    def _read_required_only(
        self,
        connection,
        context: SnapshotContext,
        required_keys: frozenset[tuple[str, ...]],
        *,
        batch_limit: int,
        portfolio_blocked: bool,
    ) -> Iterator[DatasetBatch]:
        chunk_size = min(DEFAULT_ID_CHUNK_SIZE, batch_limit)
        ordered_ids = self._ordered_required_ids(connection, required_keys, chunk_size=chunk_size)
        prop_cols, prop_joins = _portfolio_issue_joins(portfolio_blocked)
        stmt = text(
            f"SELECT i.id, i.property_id, {prop_cols}, i.space_id, "
            "i.summary, i.category, i.priority, i.status, i.reported_at_utc "
            f"FROM maintenance_issues i{prop_joins} "
            "WHERE i.id IN :ids "
            "ORDER BY i.reported_at_utc ASC, i.id ASC"
        ).bindparams(bindparam("ids", expanding=True))
        for chunk in chunked_ids(ordered_ids, chunk_size):
            rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
            projected = [self._project_required_parent(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=lambda _b: {},
                warning_extractor=self._enrichment_warnings,
            )

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("maintenance",))
        batch_limit = max(1, context.max_batch_rows)
        portfolio_blocked = "portfolio" in context.read_blocked_modules
        if scope.is_required_only:
            yield from self._read_required_only(
                connection,
                context,
                scope.required_keys or frozenset(),
                batch_limit=batch_limit,
                portfolio_blocked=portfolio_blocked,
            )
            return

        parties_blocked = "parties" in context.read_blocked_modules
        prop_cols, prop_joins = _portfolio_issue_joins(portfolio_blocked)
        party_col, party_join = _parties_join(
            parties_blocked, "i.reporter_party_id", "reporter_party_name"
        )
        base_sql = (
            f"SELECT i.id, i.property_id, {prop_cols}, i.space_id, "
            "i.inspection_observation_id, i.summary, i.description, i.category, "
            "i.category_detail, i.priority, i.status, i.reported_at_utc, i.reported_timezone, "
            "i.reporter_role, i.reporter_subject_kind, i.reporter_party_id, "
            f"i.reporter_display_name_snapshot, {party_col}, "
            "i.resolution_summary, i.resolved_at, i.cancelled_at, i.cancellation_reason "
            f"FROM maintenance_issues i{prop_joins}{party_join}"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY i.reported_at_utc ASC, i.id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (i.reported_at_utc, i.id) > (:ts, :iid) "
                    "ORDER BY i.reported_at_utc ASC, i.id ASC LIMIT :lim"
                )
                params = {"ts": cursor[0], "iid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["reported_at_utc"]), str(rows[-1]["id"]))
            projected = [self._project_full(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=lambda _b: {},
                warning_extractor=self._enrichment_warnings,
            )


class MaintenanceCostContextsExportReader:
    """Streams non-void, unreplaced maintenance/cost_contexts in (issue_id, context_id) order."""

    @property
    def owning_module(self) -> str:
        return "maintenance"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("maintenance",))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT c.id, c.issue_id, c.context_kind, c.label, c.amount_minor, "
            "c.currency_code, c.observed_on, c.source_note "
            "FROM maintenance_cost_contexts c "
            "WHERE c.voided_at IS NULL "
            "AND NOT EXISTS ("
            "SELECT 1 FROM maintenance_cost_contexts newer "
            "WHERE newer.replaces_cost_context_id = c.id)"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY c.issue_id ASC, c.id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (c.issue_id, c.id) > (:iid, :cid) "
                    "ORDER BY c.issue_id ASC, c.id ASC LIMIT :lim"
                )
                params = {"iid": cursor[0], "cid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["issue_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "context_id": str(row["id"]),
                    "issue_id": str(row["issue_id"]),
                    "context_kind": str(row["context_kind"]),
                    "label": str(row["label"]),
                    "amount": format_usd_cents(int(row["amount_minor"])),
                    "currency_code": str(row["currency_code"]),
                    "observed_on": str(row["observed_on"]),
                    "source_note": row["source_note"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_issue_refs,
            )


class MaintenanceQuotesExportReader:
    """Streams unreplaced maintenance/quotes in (issue_id, quote_id) order."""

    @property
    def owning_module(self) -> str:
        return "maintenance"

    @staticmethod
    def _project_quote_rows(
        rows: Sequence[Mapping[str, object]],
        as_of_dt: datetime,
    ) -> tuple[list[dict[str, object]], frozenset[str]]:
        projected: list[dict[str, object]] = []
        tz_fallback_ids: set[str] = set()
        for row in rows:
            if row["matched_issue_id"] is None:
                raise ExportSerializationError(
                    "missing_required_reference",
                    "Maintenance quote references a missing maintenance issue.",
                    field_name="issue_id",
                )
            status, used_fallback = _quote_status(row, as_of_dt)
            quote_id = str(row["id"])
            if used_fallback:
                tz_fallback_ids.add(quote_id)
            projected.append(
                {
                    "quote_id": quote_id,
                    "issue_id": str(row["issue_id"]),
                    "provider_party_id": str(row["provider_party_id"]),
                    "provider_name": row["provider_name"],
                    "label": str(row["label"]),
                    "scope_summary": row["scope_summary"],
                    "amount": format_usd_cents(int(row["amount_minor"])),
                    "currency_code": str(row["currency_code"]),
                    "received_on": str(row["received_on"]),
                    "valid_through": row["valid_through"],
                    "earliest_work_start_on": row["earliest_work_start_on"],
                    "estimated_work_finish_on": row["estimated_work_finish_on"],
                    "status": status,
                    "terms_notes": row["terms_notes"],
                }
            )
        return projected, frozenset(tz_fallback_ids)

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("maintenance",))
        as_of_dt = parse_as_of_utc(context.as_of_utc)
        batch_limit = max(1, context.max_batch_rows)
        portfolio_blocked = "portfolio" in context.read_blocked_modules
        parties_blocked = "parties" in context.read_blocked_modules
        prop_tz_col = (
            "NULL AS property_time_zone"
            if portfolio_blocked
            else "p.time_zone AS property_time_zone"
        )
        prop_join = "" if portfolio_blocked else " LEFT JOIN properties p ON p.id = i.property_id"
        party_col, party_join = _parties_join(
            parties_blocked, "q.provider_party_id", "provider_name"
        )
        base_sql = (
            f"SELECT q.id, q.issue_id, i.id AS matched_issue_id, q.provider_party_id, {party_col}, "
            "q.label, q.scope_summary, q.amount_minor, q.currency_code, q.received_on, "
            "q.valid_through, q.earliest_work_start_on, q.estimated_work_finish_on, "
            f"q.withdrawn_at, q.declined_at, q.terms_notes, {prop_tz_col}, "
            "i.reported_timezone AS reported_time_zone "
            "FROM maintenance_quotes q "
            f"LEFT JOIN maintenance_issues i ON i.id = q.issue_id{prop_join}{party_join} "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM maintenance_quotes newer WHERE newer.replaces_quote_id = q.id)"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY q.issue_id ASC, q.id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (q.issue_id, q.id) > (:iid, :qid) "
                    "ORDER BY q.issue_id ASC, q.id ASC LIMIT :lim"
                )
                params = {"iid": cursor[0], "qid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["issue_id"]), str(rows[-1]["id"]))
            projected, tz_fallback_ids = self._project_quote_rows(rows, as_of_dt)

            def _quote_warnings(
                batch: Sequence[Mapping[str, object]],
                fallback_ids: frozenset[str] = tz_fallback_ids,
            ) -> tuple[str, ...]:
                return tuple(
                    "optional_enrichment_unavailable"
                    for item in batch
                    if (
                        (item["provider_party_id"] is not None and item["provider_name"] is None)
                        or str(item["quote_id"]) in fallback_ids
                    )
                )

            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_issue_refs,
                warning_extractor=_quote_warnings,
            )


class MaintenanceAssignmentsExportReader:
    """Streams unreplaced maintenance/assignments in (issue_id, assigned_at_utc, assignment_id) order."""

    @property
    def owning_module(self) -> str:
        return "maintenance"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("maintenance",))
        batch_limit = max(1, context.max_batch_rows)
        parties_blocked = "parties" in context.read_blocked_modules
        party_col, party_join = _parties_join(
            parties_blocked, "a.provider_party_id", "provider_name"
        )
        base_sql = (
            f"SELECT a.id, a.issue_id, a.provider_party_id, {party_col}, a.quote_id, "
            "a.assigned_at, a.ended_at, a.selection_reason, a.instructions, a.end_reason "
            f"FROM maintenance_assignments a{party_join} "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM maintenance_assignments newer "
            "WHERE newer.replaces_assignment_id = a.id)"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY a.issue_id ASC, a.assigned_at ASC, a.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (a.issue_id, a.assigned_at, a.id) > (:iid, :ts, :aid) "
                    "ORDER BY a.issue_id ASC, a.assigned_at ASC, a.id ASC LIMIT :lim"
                )
                params = {"iid": cursor[0], "ts": cursor[1], "aid": cursor[2], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["issue_id"]), str(rows[-1]["assigned_at"]), str(rows[-1]["id"]))
            projected = [
                {
                    "assignment_id": str(row["id"]),
                    "issue_id": str(row["issue_id"]),
                    "provider_party_id": str(row["provider_party_id"]),
                    "provider_name": row["provider_name"],
                    "quote_id": row["quote_id"],
                    "assigned_at_utc": str(row["assigned_at"]),
                    "ended_at_utc": row["ended_at"],
                    "selection_reason": row["selection_reason"],
                    "instructions": row["instructions"],
                    "end_reason": row["end_reason"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_issue_refs,
                warning_extractor=_provider_enrichment_warnings,
            )


class MaintenanceAppointmentsExportReader:
    """Streams maintenance/appointments in (issue_id, starts_at_utc, appointment_id) order."""

    @property
    def owning_module(self) -> str:
        return "maintenance"

    @staticmethod
    def _project_row(row: Mapping[str, object]) -> dict[str, object]:
        starts_at_utc = str(row["starts_at_utc"])
        ends_at_utc = row["ends_at_utc"]
        tz = str(row["scheduled_timezone"])
        return {
            "appointment_id": str(row["id"]),
            "issue_id": str(row["issue_id"]),
            "assignment_id": row["assignment_id"],
            "provider_party_id": row["provider_party_id"],
            "provider_name": row["provider_name"],
            "starts_at_utc": starts_at_utc,
            "starts_local": format_local_datetime_from_utc(starts_at_utc, tz),
            "ends_at_utc": ends_at_utc,
            "ends_local": (
                format_local_datetime_from_utc(str(ends_at_utc), tz)
                if ends_at_utc is not None
                else None
            ),
            "time_zone": tz,
            "purpose": str(row["purpose"]),
            "instructions": row["instructions"],
            "entry_notice_sent_at_utc": row["entry_notice_sent_at"],
            "entry_notice_method": row["entry_notice_method"],
            "status": str(row["status"]),
            "completed_at_utc": row["completed_at"],
            "outcome_note": row["outcome_note"],
            "cancelled_at_utc": row["cancelled_at"],
            "cancellation_reason": row["cancellation_reason"],
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("maintenance",))
        batch_limit = max(1, context.max_batch_rows)
        parties_blocked = "parties" in context.read_blocked_modules
        party_col, party_join = _parties_join(
            parties_blocked, "a.provider_party_id", "provider_name"
        )
        base_sql = (
            f"SELECT a.id, a.issue_id, a.assignment_id, a.provider_party_id, {party_col}, "
            "a.starts_at_utc, a.ends_at_utc, a.scheduled_timezone, a.purpose, a.instructions, "
            "a.entry_notice_sent_at, a.entry_notice_method, a.status, a.completed_at, "
            "a.outcome_note, a.cancelled_at, a.cancellation_reason "
            f"FROM maintenance_appointments a{party_join}"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY a.issue_id ASC, a.starts_at_utc ASC, a.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (a.issue_id, a.starts_at_utc, a.id) > (:iid, :ts, :aid) "
                    "ORDER BY a.issue_id ASC, a.starts_at_utc ASC, a.id ASC LIMIT :lim"
                )
                params = {"iid": cursor[0], "ts": cursor[1], "aid": cursor[2], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (
                str(rows[-1]["issue_id"]),
                str(rows[-1]["starts_at_utc"]),
                str(rows[-1]["id"]),
            )
            projected = [self._project_row(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_issue_refs,
                warning_extractor=_provider_enrichment_warnings,
            )


class MaintenanceWorkJournalExportReader:
    """Streams latest effective maintenance/work_journal rows in (issue_id, occurred_at_utc, entry_id) order."""

    @property
    def owning_module(self) -> str:
        return "maintenance"

    @staticmethod
    def _project_row(row: Mapping[str, object]) -> dict[str, object]:
        occurred_at_utc = str(row["occurred_at_utc"])
        occurred_tz = str(row["occurred_timezone"])
        follow_up = row["follow_up_required"]
        verified = row["operator_verified"]
        return {
            "entry_id": str(row["id"]),
            "issue_id": str(row["issue_id"]),
            "assignment_id": row["assignment_id"],
            "entry_kind": str(row["effective_entry_kind"]),
            "source_kind": str(row["source_kind"]),
            "occurred_at_utc": occurred_at_utc,
            "occurred_local": format_local_datetime_from_utc(occurred_at_utc, occurred_tz),
            "time_zone": occurred_tz,
            "summary": str(row["summary"]),
            "detail": row["detail"],
            "outcome_status": row["outcome_status"],
            "outcome_summary": row["outcome_summary"],
            "follow_up_required": bool(follow_up) if follow_up is not None else None,
            "operator_verified": bool(verified) if verified is not None else None,
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("maintenance",))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT w.id, w.issue_id, w.assignment_id, "
            "CASE WHEN w.entry_kind = 'correction' THEN w.corrected_entry_kind "
            "ELSE w.entry_kind END AS effective_entry_kind, "
            "w.source_kind, w.occurred_at_utc, w.occurred_timezone, w.summary, w.detail, "
            "w.outcome_status, w.outcome_summary, w.follow_up_required, w.operator_verified "
            "FROM maintenance_work_journal_entries w "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM maintenance_work_journal_entries newer "
            "WHERE newer.corrects_entry_id = w.id)"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY w.issue_id ASC, w.occurred_at_utc ASC, w.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (w.issue_id, w.occurred_at_utc, w.id) > (:iid, :ts, :eid) "
                    "ORDER BY w.issue_id ASC, w.occurred_at_utc ASC, w.id ASC LIMIT :lim"
                )
                params = {"iid": cursor[0], "ts": cursor[1], "eid": cursor[2], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (
                str(rows[-1]["issue_id"]),
                str(rows[-1]["occurred_at_utc"]),
                str(rows[-1]["id"]),
            )
            projected = [self._project_row(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_issue_refs,
            )


class MaintenanceIssueExpensesExportReader:
    """Streams maintenance/issue_expenses ID links in (issue_id, link_id) order."""

    @property
    def owning_module(self) -> str:
        return "maintenance"

    @staticmethod
    def _project_rows(
        rows: Sequence[Mapping[str, object]],
        *,
        validate_expense: bool,
    ) -> list[dict[str, object]]:
        projected: list[dict[str, object]] = []
        for row in rows:
            if validate_expense and row["matched_expense_id"] is None:
                raise ExportSerializationError(
                    "missing_required_reference",
                    "Maintenance expense link references a missing expense.",
                    field_name="expense_id",
                )
            projected.append(
                {
                    "link_id": str(row["id"]),
                    "issue_id": str(row["issue_id"]),
                    "expense_id": str(row["expense_id"]),
                    "archived_at_utc": row["archived_at"],
                }
            )
        return projected

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("maintenance",))
        batch_limit = max(1, context.max_batch_rows)
        finance_blocked = "finance" in context.read_blocked_modules
        exp_col = "" if finance_blocked else ", e.id AS matched_expense_id"
        exp_join = "" if finance_blocked else " LEFT JOIN expenses e ON e.id = l.expense_id"
        base_sql = (
            f"SELECT l.id, l.issue_id, l.expense_id, l.archived_at{exp_col} "
            f"FROM maintenance_issue_expense_links l{exp_join}"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY l.issue_id ASC, l.id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (l.issue_id, l.id) > (:iid, :lid) "
                    "ORDER BY l.issue_id ASC, l.id ASC LIMIT :lim"
                )
                params = {"iid": cursor[0], "lid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["issue_id"]), str(rows[-1]["id"]))
            projected = self._project_rows(rows, validate_expense=not finance_blocked)
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_issue_refs,
            )


def build_maintenance_export_readers() -> dict[str, DatasetReaderPort]:
    """Return all 7 Maintenance DATA-004 module-owned dataset readers."""
    return {
        "maintenance/issues": MaintenanceIssuesExportReader(),
        "maintenance/cost_contexts": MaintenanceCostContextsExportReader(),
        "maintenance/quotes": MaintenanceQuotesExportReader(),
        "maintenance/assignments": MaintenanceAssignmentsExportReader(),
        "maintenance/appointments": MaintenanceAppointmentsExportReader(),
        "maintenance/work_journal": MaintenanceWorkJournalExportReader(),
        "maintenance/issue_expenses": MaintenanceIssueExpensesExportReader(),
    }
