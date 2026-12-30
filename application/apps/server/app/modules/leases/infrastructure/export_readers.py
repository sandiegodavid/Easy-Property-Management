"""Module-owned DATA-004 CSV export projection readers for Leases datasets."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
import json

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
    min_possible_local_day,
    parse_as_of_utc,
    yield_byte_bounded_batches,
)
from app.modules.exports.domain.formatting import (
    derive_last_included_on,
    format_basis_points_percent,
    format_usd_cents,
)

_PROPOSAL_STATUS_LABELS: Mapping[str, str] = {
    "accepted": "accepted",
    "open": "pending_unsigned",
    "rejected": "rejected_unsigned",
    "countered": "countered_unsigned",
    "withdrawn": "withdrawn_unsigned",
    "expired": "expired_unsigned",
}


def _lease_refs(batch: Sequence[Mapping[str, object]]) -> dict[str, frozenset[tuple[str, ...]]]:
    return {"leases/leases": frozenset((str(item["lease_id"]),) for item in batch)}


def _format_utilities(raw_json: object) -> str | None:
    if not raw_json:
        return None
    parsed = json.loads(str(raw_json))
    if not isinstance(parsed, dict) or not parsed:
        return None
    return ", ".join(f"{key}={parsed[key]}" for key in sorted(parsed))


def _optional_money(minor: object) -> str | None:
    if minor is None:
        return None
    return format_usd_cents(int(minor))


def _optional_percent(basis_points: object) -> str | None:
    if basis_points is None:
        return None
    return format_basis_points_percent(int(basis_points))


def _classify_one_lease_terms(
    lease_status: str,
    cutoff: str | None,
    local_day: str,
    terms: Sequence[Mapping[str, object]],
) -> list[tuple[Mapping[str, object], str]]:
    """Select eligible term versions and assign state_at_export for one lease."""
    if not terms:
        return []
    if lease_status == "draft":
        return [(term, "draft") for term in terms]
    if lease_status in {"ended", "terminated", "void"}:
        if cutoff is not None and lease_status != "void":
            applicable = [t for t in terms if str(t["effective_on"]) < cutoff]
            final_term = applicable[-1] if applicable else terms[0]
        else:
            final_term = terms[-1]
        return [(final_term, "final")]

    # Executed lease: include current operative and independently scheduled terms;
    # if no current term covers local_day, preserve the latest expired (holdover) term as final.
    current: list[tuple[Mapping[str, object], str]] = []
    scheduled: list[tuple[Mapping[str, object], str]] = []
    past: list[Mapping[str, object]] = []
    for term in terms:
        eff = str(term["effective_on"])
        ends = str(term["ends_on"]) if term["ends_on"] is not None else None
        if eff <= local_day and (ends is None or ends > local_day):
            current.append((term, "current"))
        elif eff > local_day:
            scheduled.append((term, "scheduled"))
        else:
            past.append(term)
    if current:
        return [*current, *scheduled]
    if past:
        return [(past[-1], "final"), *scheduled]
    return scheduled


def _load_eligible_terms_for_leases(
    connection,
    lease_ids: Sequence[str],
    as_of_dt: datetime,
    *,
    full_columns: bool,
) -> dict[str, list[tuple[Mapping[str, object], str]]]:
    if not lease_ids:
        return {}
    term_cols = (
        "t.id, t.lease_id, t.effective_on, t.ends_on, t.base_rent_minor, t.currency_code, "
        "t.payment_frequency, t.payment_due_day, t.agreed_security_deposit_minor, "
        "t.proration_method, t.notice_clause, t.end_of_term_behavior, "
        "t.deposit_return_window_days, t.deposit_interest_rate_basis_points, "
        "t.deposit_rule_reference"
        if full_columns
        else "t.id, t.lease_id, t.effective_on, t.ends_on"
    )
    stmt = text(
        f"SELECT {term_cols}, l.status AS lease_status, l.actual_move_out_on, "
        "l.contract_ends_on, p.time_zone "
        "FROM lease_term_versions t "
        "JOIN leases l ON l.id = t.lease_id "
        "JOIN spaces s ON s.id = l.space_id "
        "JOIN properties p ON p.id = s.property_id "
        "WHERE t.lease_id IN :lids "
        "ORDER BY t.lease_id ASC, t.effective_on ASC, t.id ASC"
    ).bindparams(bindparam("lids", expanding=True))
    grouped: dict[str, list[Mapping[str, object]]] = {lid: [] for lid in lease_ids}
    for chunk in chunked_ids(lease_ids):
        for row in connection.execute(stmt, {"lids": chunk}).mappings().all():
            grouped[str(row["lease_id"])].append(row)

    eligible: dict[str, list[tuple[Mapping[str, object], str]]] = {}
    for lid in lease_ids:
        rows = grouped[lid]
        if not rows:
            eligible[lid] = []
            continue
        head = rows[0]
        cutoff_raw = head["actual_move_out_on"] or head["contract_ends_on"]
        cutoff = str(cutoff_raw) if cutoff_raw is not None else None
        local_day = local_day_iso(as_of_dt, str(head["time_zone"]))
        eligible[lid] = _classify_one_lease_terms(
            str(head["lease_status"]), cutoff, local_day, rows
        )
    return eligible


class LeasesExportReader:
    """Streams leases/leases in (space_id, contract_starts_on, lease_id) order."""

    @property
    def owning_module(self) -> str:
        return "leases"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"portfolio/spaces": frozenset((str(item["space_id"]),) for item in batch)}

    @staticmethod
    def _project_required_parent(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "lease_id": str(row["id"]),
            "space_id": str(row["space_id"]),
            "space_name": str(row["space_name"]),
            "property_id": str(row["property_id"]),
            "property_name": str(row["property_name"]),
            "lease_kind": str(row["lease_kind"]),
            "status": str(row["status"]),
            "contract_starts_on": None,
            "contract_ends_on_exclusive": None,
            "contract_last_included_on": None,
            "occupancy_starts_on": None,
            "executed_on": None,
            "actual_move_out_on": None,
            "end_reason": None,
            "utilities": None,
            "max_occupants": None,
            "pet_policy": None,
            "smoking_policy": None,
            "subletting_policy": None,
            "short_stay_policy": None,
            "renters_insurance_required": None,
            "renters_insurance_min_liability": None,
            "early_termination_terms": None,
            "policy_notes": None,
            "notes": None,
        }

    @staticmethod
    def _project_full(row: Mapping[str, object]) -> dict[str, object]:
        ends_on = row["contract_ends_on"]
        ins_req = row["renters_insurance_required"]
        return {
            "lease_id": str(row["id"]),
            "space_id": str(row["space_id"]),
            "space_name": str(row["space_name"]),
            "property_id": str(row["property_id"]),
            "property_name": str(row["property_name"]),
            "lease_kind": str(row["lease_kind"]),
            "status": str(row["status"]),
            "contract_starts_on": row["contract_starts_on"],
            "contract_ends_on_exclusive": ends_on,
            "contract_last_included_on": derive_last_included_on(
                str(ends_on) if ends_on is not None else None
            ),
            "occupancy_starts_on": row["occupancy_starts_on"],
            "executed_on": row["executed_on"],
            "actual_move_out_on": row["actual_move_out_on"],
            "end_reason": row["end_reason"],
            "utilities": _format_utilities(row["utilities"]),
            "max_occupants": int(row["max_occupants"])
            if row["max_occupants"] is not None
            else None,
            "pet_policy": row["pet_policy"],
            "smoking_policy": row["smoking_policy"],
            "subletting_policy": row["subletting_policy"],
            "short_stay_policy": row["short_stay_policy"],
            "renters_insurance_required": bool(ins_req) if ins_req is not None else None,
            "renters_insurance_min_liability": _optional_money(
                row["renters_insurance_min_liability_minor"]
            ),
            "early_termination_terms": row["early_termination_terms"],
            "policy_notes": row["policy_notes"],
            "notes": row["notes"],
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
        triples: list[tuple[str, str, str]] = []
        stmt = text(
            "SELECT space_id, contract_starts_on, id FROM leases WHERE id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        for chunk in chunked_ids(raw_ids):
            for row in connection.execute(stmt, {"ids": chunk}).all():
                triples.append((str(row[0]), str(row[1]), str(row[2])))
        triples.sort()
        return [lid for _, _, lid in triples]

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("leases", "portfolio"))
        batch_limit = max(1, context.max_batch_rows)
        if scope.is_required_only:
            chunk_size = min(DEFAULT_ID_CHUNK_SIZE, batch_limit)
            ordered_ids = self._ordered_required_ids(
                connection, scope.required_keys or frozenset(), chunk_size=chunk_size
            )
            stmt = text(
                "SELECT l.id, l.space_id, s.display_name AS space_name, "
                "s.property_id, p.display_name AS property_name, l.lease_kind, l.status "
                "FROM leases l "
                "JOIN spaces s ON s.id = l.space_id "
                "JOIN properties p ON p.id = s.property_id "
                "WHERE l.id IN :ids "
                "ORDER BY l.space_id ASC, l.contract_starts_on ASC, l.id ASC"
            ).bindparams(bindparam("ids", expanding=True))
            for chunk in chunked_ids(ordered_ids, chunk_size):
                rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
                projected = [self._project_required_parent(r) for r in rows]
                yield from yield_byte_bounded_batches(
                    projected,
                    max_batch_bytes=context.max_batch_bytes,
                    ref_extractor=self._extract_refs,
                )
            return

        base_sql = (
            "SELECT l.id, l.space_id, s.display_name AS space_name, "
            "s.property_id, p.display_name AS property_name, l.lease_kind, l.status, "
            "l.contract_starts_on, l.contract_ends_on, l.occupancy_starts_on, l.executed_on, "
            "l.actual_move_out_on, l.end_reason, l.utilities, l.max_occupants, "
            "l.pet_policy, l.smoking_policy, l.subletting_policy, l.short_stay_policy, "
            "l.renters_insurance_required, l.renters_insurance_min_liability_minor, "
            "l.early_termination_terms, l.policy_notes, l.notes "
            "FROM leases l "
            "JOIN spaces s ON s.id = l.space_id "
            "JOIN properties p ON p.id = s.property_id"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY l.space_id ASC, l.contract_starts_on ASC, l.id ASC "
                    "LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (l.space_id, l.contract_starts_on, l.id) > (:sid, :start, :lid) "
                    "ORDER BY l.space_id ASC, l.contract_starts_on ASC, l.id ASC LIMIT :lim"
                )
                params = {
                    "sid": cursor[0],
                    "start": cursor[1],
                    "lid": cursor[2],
                    "lim": batch_limit,
                }
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (
                str(rows[-1]["space_id"]),
                str(rows[-1]["contract_starts_on"]),
                str(rows[-1]["id"]),
            )
            projected = [self._project_full(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class LeaseTermsExportReader:
    """Streams eligible leases/lease_terms in (lease_id, effective_on, term_id) order."""

    @property
    def owning_module(self) -> str:
        return "leases"

    @staticmethod
    def _project_required_parent(row: Mapping[str, object], state: str) -> dict[str, object]:
        ends_on = row["ends_on"]
        return {
            "term_id": str(row["id"]),
            "lease_id": str(row["lease_id"]),
            "effective_on": row["effective_on"],
            "ends_on_exclusive": ends_on,
            "last_included_on": derive_last_included_on(
                str(ends_on) if ends_on is not None else None
            ),
            "state_at_export": state,
            "base_rent": None,
            "currency_code": None,
            "payment_frequency": None,
            "payment_due_day": None,
            "agreed_security_deposit": None,
            "proration_method": None,
            "notice_clause": None,
            "end_of_term_behavior": None,
            "deposit_return_window_days": None,
            "deposit_interest_rate_percent": None,
            "deposit_rule_reference": None,
        }

    @staticmethod
    def _project_full(row: Mapping[str, object], state: str) -> dict[str, object]:
        ends_on = row["ends_on"]
        return {
            "term_id": str(row["id"]),
            "lease_id": str(row["lease_id"]),
            "effective_on": row["effective_on"],
            "ends_on_exclusive": ends_on,
            "last_included_on": derive_last_included_on(
                str(ends_on) if ends_on is not None else None
            ),
            "state_at_export": state,
            "base_rent": format_usd_cents(int(row["base_rent_minor"])),
            "currency_code": str(row["currency_code"]),
            "payment_frequency": str(row["payment_frequency"]),
            "payment_due_day": int(row["payment_due_day"])
            if row["payment_due_day"] is not None
            else None,
            "agreed_security_deposit": format_usd_cents(int(row["agreed_security_deposit_minor"])),
            "proration_method": str(row["proration_method"]),
            "notice_clause": row["notice_clause"],
            "end_of_term_behavior": row["end_of_term_behavior"],
            "deposit_return_window_days": int(row["deposit_return_window_days"])
            if row["deposit_return_window_days"] is not None
            else None,
            "deposit_interest_rate_percent": _optional_percent(
                row["deposit_interest_rate_basis_points"]
            ),
            "deposit_rule_reference": row["deposit_rule_reference"],
        }

    def _read_required_only(
        self,
        connection,
        context: SnapshotContext,
        required_keys: frozenset[tuple[str, ...]],
        as_of_dt: datetime,
    ) -> Iterator[DatasetBatch]:
        wanted_term_ids = {key[0] for key in required_keys}
        if not wanted_term_ids:
            return
        lease_stmt = text(
            "SELECT DISTINCT lease_id FROM lease_term_versions WHERE id IN :tids"
        ).bindparams(bindparam("tids", expanding=True))
        lease_ids_set: set[str] = set()
        for chunk in chunked_ids(sorted(wanted_term_ids)):
            for row in connection.execute(lease_stmt, {"tids": chunk}).all():
                lease_ids_set.add(str(row[0]))
        ordered_lease_ids = sorted(lease_ids_set)
        chunk_size = min(DEFAULT_ID_CHUNK_SIZE, max(1, context.max_batch_rows))
        for lease_chunk in chunked_ids(ordered_lease_ids, chunk_size):
            eligible = _load_eligible_terms_for_leases(
                connection, lease_chunk, as_of_dt, full_columns=False
            )
            projected = [
                self._project_required_parent(term, state)
                for lid in lease_chunk
                for term, state in eligible.get(lid, ())
                if str(term["id"]) in wanted_term_ids
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_lease_refs,
            )

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("leases", "portfolio"))
        as_of_dt = parse_as_of_utc(context.as_of_utc)
        if scope.is_required_only:
            yield from self._read_required_only(
                connection, context, scope.required_keys or frozenset(), as_of_dt
            )
            return

        batch_limit = max(1, context.max_batch_rows)
        last_lid: str | None = None
        while True:
            if last_lid is None:
                stmt = text("SELECT id FROM leases ORDER BY id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text("SELECT id FROM leases WHERE id > :lid ORDER BY id ASC LIMIT :lim")
                params = {"lid": last_lid, "lim": batch_limit}
            lease_ids = [str(row[0]) for row in connection.execute(stmt, params).all()]
            if not lease_ids:
                break
            last_lid = lease_ids[-1]
            eligible = _load_eligible_terms_for_leases(
                connection, lease_ids, as_of_dt, full_columns=True
            )
            projected = [
                self._project_full(term, state)
                for lid in lease_ids
                for term, state in eligible.get(lid, ())
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_lease_refs,
            )


class RecurringChargesExportReader:
    """Streams leases/recurring_charges for eligible terms in (term_id, sort_order, charge_id)."""

    @property
    def owning_module(self) -> str:
        return "leases"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"leases/lease_terms": frozenset((str(item["term_id"]),) for item in batch)}

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("leases", "portfolio"))
        as_of_dt = parse_as_of_utc(context.as_of_utc)
        min_local_day = min_possible_local_day(as_of_dt)
        batch_limit = max(1, context.max_batch_rows)
        # Conservative timezone-safe SQL filter excludes strictly superseded historical
        # executed-lease terms before pagination while exact per-lease evaluation runs in Python.
        base_sql = (
            "SELECT c.id, c.lease_term_id, c.charge_kind, c.label, c.amount_minor, "
            "c.prorate, c.sort_order, t.lease_id, t.currency_code "
            "FROM lease_term_recurring_charges c "
            "JOIN lease_term_versions t ON t.id = c.lease_term_id "
            "JOIN leases l ON l.id = t.lease_id "
            "WHERE NOT ("
            "l.status = 'executed' AND t.ends_on IS NOT NULL AND t.ends_on <= :min_local_day "
            "AND EXISTS ("
            "SELECT 1 FROM lease_term_versions later "
            "WHERE later.lease_id = t.lease_id "
            "AND later.effective_on <= :min_local_day "
            "AND (later.effective_on, later.id) > (t.effective_on, t.id)"
            "))"
        )
        eligible_cache: dict[str, set[str]] = {}
        cursor: tuple[str, int, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY c.lease_term_id ASC, c.sort_order ASC, c.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"min_local_day": min_local_day, "lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (c.lease_term_id, c.sort_order, c.id) > (:tid, :ord, :cid) "
                    "ORDER BY c.lease_term_id ASC, c.sort_order ASC, c.id ASC LIMIT :lim"
                )
                params = {
                    "min_local_day": min_local_day,
                    "tid": cursor[0],
                    "ord": cursor[1],
                    "cid": cursor[2],
                    "lim": batch_limit,
                }
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (
                str(rows[-1]["lease_term_id"]),
                int(rows[-1]["sort_order"]),
                str(rows[-1]["id"]),
            )
            unseen_leases = sorted(
                {str(row["lease_id"]) for row in rows if str(row["lease_id"]) not in eligible_cache}
            )
            if unseen_leases:
                loaded = _load_eligible_terms_for_leases(
                    connection, unseen_leases, as_of_dt, full_columns=False
                )
                for lid, entries in loaded.items():
                    eligible_cache[lid] = {str(term["id"]) for term, _ in entries}
            projected = [
                {
                    "charge_id": str(row["id"]),
                    "term_id": str(row["lease_term_id"]),
                    "charge_kind": str(row["charge_kind"]),
                    "label": str(row["label"]),
                    "amount": format_usd_cents(int(row["amount_minor"])),
                    "currency_code": str(row["currency_code"]),
                    "prorate": bool(row["prorate"]),
                    "sort_order": int(row["sort_order"]),
                }
                for row in rows
                if str(row["lease_term_id"]) in eligible_cache.get(str(row["lease_id"]), set())
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class LeaseParticipantsExportReader:
    """Streams leases/lease_participants in (lease_id, participant_id) order."""

    @property
    def owning_module(self) -> str:
        return "leases"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {
            "leases/leases": frozenset((str(item["lease_id"]),) for item in batch),
            "people/parties": frozenset((str(item["tenant_party_id"]),) for item in batch),
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("leases", "parties"))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT lp.id, lp.lease_id, lp.tenant_party_id, p.display_name AS tenant_name, "
            "lp.participant_role, lp.starts_on, lp.ends_on, lp.notes "
            "FROM lease_participants lp JOIN parties p ON p.id = lp.tenant_party_id"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY lp.lease_id ASC, lp.id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (lp.lease_id, lp.id) > (:lid, :pid) "
                    "ORDER BY lp.lease_id ASC, lp.id ASC LIMIT :lim"
                )
                params = {"lid": cursor[0], "pid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["lease_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "participant_id": str(row["id"]),
                    "lease_id": str(row["lease_id"]),
                    "tenant_party_id": str(row["tenant_party_id"]),
                    "tenant_name": str(row["tenant_name"]),
                    "participant_role": str(row["participant_role"]),
                    "starts_on": row["starts_on"],
                    "ends_on_exclusive": row["ends_on"],
                    "last_included_on": derive_last_included_on(
                        str(row["ends_on"]) if row["ends_on"] is not None else None
                    ),
                    "notes": row["notes"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class LeaseOperatingNotesExportReader:
    """Streams current (non-superseded) leases/lease_operating_notes."""

    @property
    def owning_module(self) -> str:
        return "leases"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        refs: dict[str, frozenset[tuple[str, ...]]] = {
            "leases/leases": frozenset((str(item["lease_id"]),) for item in batch)
        }
        members = frozenset(
            (str(item["recorded_by_member_id"]),)
            for item in batch
            if item["recorded_by_member_id"] is not None
        )
        if members:
            refs["people/workspace_members"] = members
        return refs

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("leases",))
        batch_limit = max(1, context.max_batch_rows)
        operator_blocked = "operator" in context.read_blocked_modules
        member_join = (
            ""
            if operator_blocked
            else (
                " LEFT JOIN workspace_member_profiles mp "
                "ON mp.member_id = n.actor_reference AND n.actor_kind = 'hosted_operator'"
            )
        )
        member_col = (
            "NULL AS resolved_member_id"
            if operator_blocked
            else "mp.member_id AS resolved_member_id"
        )
        base_sql = (
            f"SELECT n.id, n.lease_id, n.category, n.effective_on, n.note, n.source_reference, "
            f"n.recorded_at, n.actor_kind, n.actor_reference, {member_col} "
            f"FROM lease_operating_notes n{member_join} "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM lease_operating_notes newer WHERE newer.supersedes_id = n.id"
            ")"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY n.lease_id ASC, n.recorded_at ASC, n.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (n.lease_id, n.recorded_at, n.id) > (:lid, :rec, :nid) "
                    "ORDER BY n.lease_id ASC, n.recorded_at ASC, n.id ASC LIMIT :lim"
                )
                params = {"lid": cursor[0], "rec": cursor[1], "nid": cursor[2], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["lease_id"]), str(rows[-1]["recorded_at"]), str(rows[-1]["id"]))
            blocked_ids = {
                str(row["id"])
                for row in rows
                if operator_blocked
                and row["actor_kind"] == "hosted_operator"
                and row["actor_reference"] is not None
            }
            projected = [
                {
                    "note_id": str(row["id"]),
                    "lease_id": str(row["lease_id"]),
                    "category": str(row["category"]),
                    "effective_on": row["effective_on"],
                    "note": row["note"],
                    "source_reference": row["source_reference"],
                    "recorded_at_utc": row["recorded_at"],
                    "recorded_by_member_id": (
                        str(row["resolved_member_id"])
                        if row["resolved_member_id"] is not None
                        else None
                    ),
                }
                for row in rows
            ]

            def _warn_blocked(
                batch: Sequence[Mapping[str, object]],
                unres: set[str] = blocked_ids,
            ) -> tuple[str, ...]:
                return tuple(
                    "optional_enrichment_unavailable"
                    for item in batch
                    if str(item["note_id"]) in unres
                )

            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
                warning_extractor=_warn_blocked if blocked_ids else None,
            )


class RenewalOptionsExportReader:
    """Streams leases/renewal_options in (lease_id, option_id) order."""

    @property
    def owning_module(self) -> str:
        return "leases"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("leases",))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT id, lease_id, status, proposed_starts_on, proposed_ends_on, "
            "notice_due_on, response_due_on, decided_on, notes FROM lease_renewal_options"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY lease_id ASC, id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (lease_id, id) > (:lid, :oid) "
                    "ORDER BY lease_id ASC, id ASC LIMIT :lim"
                )
                params = {"lid": cursor[0], "oid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["lease_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "option_id": str(row["id"]),
                    "lease_id": str(row["lease_id"]),
                    "status": str(row["status"]),
                    "proposed_starts_on": row["proposed_starts_on"],
                    "proposed_ends_on_exclusive": row["proposed_ends_on"],
                    "notice_due_on": row["notice_due_on"],
                    "response_due_on": row["response_due_on"],
                    "decided_on": row["decided_on"],
                    "notes": row["notes"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_lease_refs,
            )


class TerminationCasesExportReader:
    """Streams leases/termination_cases in (lease_id, case_id) order."""

    @property
    def owning_module(self) -> str:
        return "leases"

    @staticmethod
    def _project_required_parent(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "case_id": str(row["id"]),
            "lease_id": str(row["lease_id"]),
            "status": str(row["status"]),
            "reason": str(row["reason"]),
            "notice_received_on": None,
            "requested_termination_on": None,
            "expected_move_out_on": None,
            "agreed_termination_on": None,
            "accepted_on": None,
            "completed_on": None,
            "tenant_explanation": None,
            "contract_clause_reference": None,
            "operator_notes": None,
        }

    @staticmethod
    def _project_full(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "case_id": str(row["id"]),
            "lease_id": str(row["lease_id"]),
            "status": str(row["status"]),
            "reason": str(row["reason"]),
            "notice_received_on": row["notice_received_on"],
            "requested_termination_on": row["requested_termination_on"],
            "expected_move_out_on": row["expected_move_out_on"],
            "agreed_termination_on": row["agreed_termination_on"],
            "accepted_on": row["accepted_on"],
            "completed_on": row["completed_on"],
            "tenant_explanation": row["tenant_explanation"],
            "contract_clause_reference": row["contract_clause_reference"],
            "operator_notes": row["operator_notes"],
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
        stmt = text("SELECT lease_id, id FROM lease_termination_cases WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        )
        for chunk in chunked_ids(raw_ids):
            for row in connection.execute(stmt, {"ids": chunk}).all():
                pairs.append((str(row[0]), str(row[1])))
        pairs.sort()
        return [cid for _, cid in pairs]

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("leases",))
        batch_limit = max(1, context.max_batch_rows)
        if scope.is_required_only:
            chunk_size = min(DEFAULT_ID_CHUNK_SIZE, batch_limit)
            ordered_ids = self._ordered_required_ids(
                connection, scope.required_keys or frozenset(), chunk_size=chunk_size
            )
            stmt = text(
                "SELECT id, lease_id, status, reason FROM lease_termination_cases "
                "WHERE id IN :ids ORDER BY lease_id ASC, id ASC"
            ).bindparams(bindparam("ids", expanding=True))
            for chunk in chunked_ids(ordered_ids, chunk_size):
                rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
                projected = [self._project_required_parent(r) for r in rows]
                yield from yield_byte_bounded_batches(
                    projected,
                    max_batch_bytes=context.max_batch_bytes,
                    ref_extractor=_lease_refs,
                )
            return

        base_sql = (
            "SELECT id, lease_id, status, reason, notice_received_on, "
            "requested_termination_on, expected_move_out_on, agreed_termination_on, "
            "accepted_on, completed_on, tenant_explanation, contract_clause_reference, "
            "operator_notes FROM lease_termination_cases"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY lease_id ASC, id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (lease_id, id) > (:lid, :cid) "
                    "ORDER BY lease_id ASC, id ASC LIMIT :lim"
                )
                params = {"lid": cursor[0], "cid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["lease_id"]), str(rows[-1]["id"]))
            projected = [self._project_full(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_lease_refs,
            )


class TerminationProposalsExportReader:
    """Streams latest applicable termination proposals (incl. pending) with explicit labels."""

    @property
    def owning_module(self) -> str:
        return "leases"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"leases/termination_cases": frozenset((str(item["case_id"]),) for item in batch)}

    @staticmethod
    def _select_case_proposals(
        proposals: Sequence[Mapping[str, object]],
    ) -> list[Mapping[str, object]]:
        if not proposals:
            return []
        active = [row for row in proposals if str(row["status"]) in {"accepted", "open"}]
        chosen = active if active else [proposals[-1]]
        return sorted(chosen, key=lambda item: str(item["id"]))

    @staticmethod
    def _project_row(row: Mapping[str, object]) -> dict[str, object]:
        raw_status = str(row["status"])
        return {
            "proposal_id": str(row["id"]),
            "case_id": str(row["termination_case_id"]),
            "status": _PROPOSAL_STATUS_LABELS.get(raw_status, f"{raw_status}_unsigned"),
            "proposed_termination_on": row["proposed_termination_on"],
            "expected_move_out_on": row["expected_move_out_on"],
            "rent_responsibility_ends_on": row["rent_responsibility_ends_on"],
            "termination_fee": _optional_money(row["termination_fee_minor"]),
            "currency_code": row["currency_code"],
            "fee_waived": bool(row["fee_waived"]),
            "replacement_tenant_condition": row["replacement_tenant_condition"],
            "access_arrangement": row["access_arrangement"],
            "other_terms": row["other_terms"],
            "response_due_on": row["response_due_on"],
            "decided_on": row["decided_on"],
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("leases",))
        batch_limit = max(1, context.max_batch_rows)
        detail_stmt = text(
            "SELECT id, termination_case_id, proposal_version, proposed_termination_on, "
            "expected_move_out_on, rent_responsibility_ends_on, termination_fee_minor, "
            "currency_code, fee_waived, replacement_tenant_condition, access_arrangement, "
            "other_terms, response_due_on, status, decided_on "
            "FROM lease_termination_proposals "
            "WHERE termination_case_id IN :cids "
            "ORDER BY termination_case_id ASC, proposal_version ASC, id ASC"
        ).bindparams(bindparam("cids", expanding=True))

        last_case_id: str | None = None
        while True:
            if last_case_id is None:
                case_stmt = text(
                    "SELECT DISTINCT termination_case_id FROM lease_termination_proposals "
                    "ORDER BY termination_case_id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                case_stmt = text(
                    "SELECT DISTINCT termination_case_id FROM lease_termination_proposals "
                    "WHERE termination_case_id > :cid ORDER BY termination_case_id ASC LIMIT :lim"
                )
                params = {"cid": last_case_id, "lim": batch_limit}
            case_ids = [str(row[0]) for row in connection.execute(case_stmt, params).all()]
            if not case_ids:
                break
            last_case_id = case_ids[-1]
            grouped: dict[str, list[Mapping[str, object]]] = {cid: [] for cid in case_ids}
            for chunk in chunked_ids(case_ids):
                for row in connection.execute(detail_stmt, {"cids": chunk}).mappings().all():
                    grouped[str(row["termination_case_id"])].append(row)
            projected = [
                self._project_row(item)
                for cid in case_ids
                for item in self._select_case_proposals(grouped[cid])
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


def build_leases_export_readers() -> dict[str, DatasetReaderPort]:
    """Return all eight Milestone A Leases export dataset readers."""
    return {
        "leases/leases": LeasesExportReader(),
        "leases/lease_terms": LeaseTermsExportReader(),
        "leases/recurring_charges": RecurringChargesExportReader(),
        "leases/lease_participants": LeaseParticipantsExportReader(),
        "leases/lease_operating_notes": LeaseOperatingNotesExportReader(),
        "leases/renewal_options": RenewalOptionsExportReader(),
        "leases/termination_cases": TerminationCasesExportReader(),
        "leases/termination_proposals": TerminationProposalsExportReader(),
    }
