"""Module-owned DATA-004 CSV export projection readers for Providers & Categories."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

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
    yield_byte_bounded_batches,
)
from app.modules.exports.domain.formatting import ExportSerializationError


def _provider_refs(batch: Sequence[Mapping[str, object]]) -> dict[str, frozenset[tuple[str, ...]]]:
    return {"people/providers": frozenset((str(item["provider_party_id"]),) for item in batch)}


class ProvidersExportReader:
    """Streams people/providers in party_id order without ever selecting official ID values."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"people/parties": frozenset((str(item["party_id"]),) for item in batch)}

    @staticmethod
    def _project_required_parent(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "party_id": str(row["party_id"]),
            "display_name": str(row["display_name"]),
            "selection_status": str(row["selection_status"]),
            "selection_reason": None,
            "identification_recorded": None,
            "status": "archived" if row["archived_at"] is not None else "active",
            "archived_at_utc": row["archived_at"],
            "notes": None,
        }

    @staticmethod
    def _project_full(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "party_id": str(row["party_id"]),
            "display_name": str(row["display_name"]),
            "selection_status": str(row["selection_status"]),
            "selection_reason": row["selection_reason"],
            "identification_recorded": bool(row["identification_recorded"]),
            "status": "archived" if row["archived_at"] is not None else "active",
            "archived_at_utc": row["archived_at"],
            "notes": row["notes"],
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("vendors", "parties"))
        batch_limit = max(1, context.max_batch_rows)
        if scope.is_required_only:
            ids = sorted(key[0] for key in (scope.required_keys or ()))
            stmt = text(
                "SELECT pr.party_id, p.display_name, pr.selection_status, pr.archived_at "
                "FROM provider_profiles pr JOIN parties p ON p.id = pr.party_id "
                "WHERE pr.party_id IN :ids ORDER BY pr.party_id ASC"
            ).bindparams(bindparam("ids", expanding=True))
            for chunk in chunked_ids(ids, min(DEFAULT_ID_CHUNK_SIZE, batch_limit)):
                rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
                projected = [self._project_required_parent(r) for r in rows]
                yield from yield_byte_bounded_batches(
                    projected,
                    max_batch_bytes=context.max_batch_bytes,
                    ref_extractor=self._extract_refs,
                )
            return

        # Never select official_ids_json raw text; compute boolean presence in SQL.
        base_sql = (
            "SELECT pr.party_id, p.display_name, pr.selection_status, pr.selection_reason, "
            "CASE WHEN json_array_length(pr.official_ids_json) > 0 THEN 1 ELSE 0 END "
            "AS identification_recorded, "
            "pr.archived_at, pr.notes "
            "FROM provider_profiles pr JOIN parties p ON p.id = pr.party_id"
        )
        last_pid: str | None = None
        while True:
            if last_pid is None:
                stmt = text(f"{base_sql} ORDER BY pr.party_id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE pr.party_id > :pid ORDER BY pr.party_id ASC LIMIT :lim"
                )
                params = {"pid": last_pid, "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            last_pid = str(rows[-1]["party_id"])
            projected = [self._project_full(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class ProviderCategoriesExportReader:
    """Streams people/provider_categories in (display_order, category_id) order."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    @staticmethod
    def _project_required_parent(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "category_id": str(row["id"]),
            "display_name": str(row["display_name"]),
            "description": None,
            "display_order": None,
            "status": "archived" if row["archived_at"] is not None else "active",
            "archived_at_utc": row["archived_at"],
        }

    @staticmethod
    def _project_full(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "category_id": str(row["id"]),
            "display_name": str(row["display_name"]),
            "description": row["description"],
            "display_order": int(row["display_order"]),
            "status": "archived" if row["archived_at"] is not None else "active",
            "archived_at_utc": row["archived_at"],
        }

    def _ordered_required_ids(
        self,
        connection,
        required_keys: frozenset[tuple[str, ...]],
        *,
        chunk_size: int,
    ) -> list[str]:
        raw_ids = sorted(key[0] for key in required_keys)
        if len(raw_ids) <= chunk_size:
            return raw_ids
        pairs: list[tuple[int, str]] = []
        stmt = text(
            "SELECT display_order, id FROM provider_categories WHERE id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        for chunk in chunked_ids(raw_ids):
            for row in connection.execute(stmt, {"ids": chunk}).all():
                pairs.append((int(row[0]), str(row[1])))
        pairs.sort()
        return [cid for _, cid in pairs]

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("vendors",))
        batch_limit = max(1, context.max_batch_rows)
        if scope.is_required_only:
            chunk_size = min(DEFAULT_ID_CHUNK_SIZE, batch_limit)
            ordered_ids = self._ordered_required_ids(
                connection, scope.required_keys or frozenset(), chunk_size=chunk_size
            )
            stmt = text(
                "SELECT id, display_name, archived_at FROM provider_categories "
                "WHERE id IN :ids ORDER BY display_order ASC, id ASC"
            ).bindparams(bindparam("ids", expanding=True))
            for chunk in chunked_ids(ordered_ids, chunk_size):
                rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
                projected = [self._project_required_parent(r) for r in rows]
                yield from yield_byte_bounded_batches(
                    projected, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda _r: {}
                )
            return

        base_sql = (
            "SELECT id, display_name, description, display_order, archived_at "
            "FROM provider_categories"
        )
        cursor: tuple[int, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY display_order ASC, id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (display_order, id) > (:ord, :cid) "
                    "ORDER BY display_order ASC, id ASC LIMIT :lim"
                )
                params = {"ord": cursor[0], "cid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (int(rows[-1]["display_order"]), str(rows[-1]["id"]))
            projected = [self._project_full(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda _r: {}
            )


class ProviderCategoryAssignmentsExportReader:
    """Streams people/provider_category_assignments in (provider_party_id, category_id, id) order."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {
            "people/providers": frozenset((str(item["provider_party_id"]),) for item in batch),
            "people/provider_categories": frozenset((str(item["category_id"]),) for item in batch),
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("vendors",))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT a.id, a.provider_party_id, a.category_id, c.display_name AS category_name, "
            "a.archived_at "
            "FROM provider_category_assignments a "
            "JOIN provider_categories c ON c.id = a.category_id"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY a.provider_party_id ASC, a.category_id ASC, a.id ASC "
                    "LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (a.provider_party_id, a.category_id, a.id) > (:pid, :cid, :aid) "
                    "ORDER BY a.provider_party_id ASC, a.category_id ASC, a.id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "cid": cursor[1], "aid": cursor[2], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (
                str(rows[-1]["provider_party_id"]),
                str(rows[-1]["category_id"]),
                str(rows[-1]["id"]),
            )
            projected = [
                {
                    "assignment_id": str(row["id"]),
                    "provider_party_id": str(row["provider_party_id"]),
                    "category_id": str(row["category_id"]),
                    "category_name": row["category_name"],
                    "status": "archived" if row["archived_at"] is not None else "active",
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class ProviderServicesExportReader:
    """Streams people/provider_services in (provider_party_id, service_id) order."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("vendors",))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = "SELECT id, party_id, display_name, archived_at FROM provider_services"
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY party_id ASC, id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (party_id, id) > (:pid, :sid) "
                    "ORDER BY party_id ASC, id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "sid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["party_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "service_id": str(row["id"]),
                    "provider_party_id": str(row["party_id"]),
                    "display_name": str(row["display_name"]),
                    "status": "archived" if row["archived_at"] is not None else "active",
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_provider_refs,
            )


class ProviderServiceAreasExportReader:
    """Streams people/provider_service_areas in (provider_party_id, area_id) order."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("vendors",))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT id, party_id, display_name, country_code, archived_at "
            "FROM provider_service_areas"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY party_id ASC, id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (party_id, id) > (:pid, :aid) "
                    "ORDER BY party_id ASC, id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "aid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["party_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "area_id": str(row["id"]),
                    "provider_party_id": str(row["party_id"]),
                    "display_name": str(row["display_name"]),
                    "country_code": row["country_code"] or None,
                    "status": "archived" if row["archived_at"] is not None else "active",
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_provider_refs,
            )


class ProviderWorkHistoryExportReader:
    """Streams people/provider_work_history in (provider_party_id, performed_on, work_id) order."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    @staticmethod
    def _enrichment_warnings(batch: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
        return tuple(
            "optional_enrichment_unavailable"
            for item in batch
            if item["property_id"] is not None and item["property_name"] is None
        )

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("vendors",))
        batch_limit = max(1, context.max_batch_rows)
        portfolio_blocked = "portfolio" in context.read_blocked_modules
        join_props = "" if portfolio_blocked else " LEFT JOIN properties p ON p.id = w.property_id"
        prop_name_col = (
            "NULL AS property_name" if portfolio_blocked else "p.display_name AS property_name"
        )
        base_sql = (
            f"SELECT w.id, w.party_id, w.property_id, {prop_name_col}, "
            "w.performed_on, w.summary, w.outcome_notes, w.archived_at "
            f"FROM provider_work_history w{join_props}"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY w.party_id ASC, w.performed_on ASC, w.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (w.party_id, w.performed_on, w.id) > (:pid, :perf, :wid) "
                    "ORDER BY w.party_id ASC, w.performed_on ASC, w.id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "perf": cursor[1], "wid": cursor[2], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["party_id"]), str(rows[-1]["performed_on"]), str(rows[-1]["id"]))
            projected = [
                {
                    "work_id": str(row["id"]),
                    "provider_party_id": str(row["party_id"]),
                    "property_id": row["property_id"],
                    "property_name": row["property_name"],
                    "performed_on": row["performed_on"],
                    "summary": str(row["summary"]),
                    "outcome_notes": row["outcome_notes"],
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_provider_refs,
                warning_extractor=self._enrichment_warnings,
            )


class ProviderReferencesExportReader:
    """Streams opt-in people/provider_references in (provider_party_id, reference_id) order."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("vendors",))
        if not context.disclosures.include_provider_references:
            raise ExportSerializationError(
                "disclosure_required",
                "Provider references require explicit provider_references opt-in.",
            )
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT id, party_id, reference_name, organization_name, relationship, "
            "email, phone, notes, archived_at FROM provider_references"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY party_id ASC, id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (party_id, id) > (:pid, :rid) "
                    "ORDER BY party_id ASC, id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "rid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["party_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "reference_id": str(row["id"]),
                    "provider_party_id": str(row["party_id"]),
                    "reference_name": row["reference_name"],
                    "organization_name": row["organization_name"],
                    "relationship": row["relationship"],
                    "email": row["email"],
                    "phone": row["phone"],
                    "notes": row["notes"],
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_provider_refs,
            )


class ProviderReputationLinksExportReader:
    """Streams opt-in people/provider_reputation_links in (provider_party_id, link_id) order."""

    @property
    def owning_module(self) -> str:
        return "vendors"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("vendors",))
        if not context.disclosures.include_provider_references:
            raise ExportSerializationError(
                "disclosure_required",
                "Provider reputation links require explicit provider_references opt-in.",
            )
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT id, party_id, source_kind, source_name, url, last_checked_on, "
            "notes, archived_at FROM provider_reputation_links"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY party_id ASC, id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (party_id, id) > (:pid, :lid) "
                    "ORDER BY party_id ASC, id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "lid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["party_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "link_id": str(row["id"]),
                    "provider_party_id": str(row["party_id"]),
                    "source_kind": str(row["source_kind"]),
                    "source_name": row["source_name"],
                    "url": str(row["url"]),
                    "last_checked_on": row["last_checked_on"],
                    "notes": row["notes"],
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=_provider_refs,
            )


def build_vendors_export_readers() -> dict[str, DatasetReaderPort]:
    """Return all eight Milestone A Vendors/Providers export dataset readers."""
    return {
        "people/providers": ProvidersExportReader(),
        "people/provider_categories": ProviderCategoriesExportReader(),
        "people/provider_category_assignments": ProviderCategoryAssignmentsExportReader(),
        "people/provider_services": ProviderServicesExportReader(),
        "people/provider_service_areas": ProviderServiceAreasExportReader(),
        "people/provider_work_history": ProviderWorkHistoryExportReader(),
        "people/provider_references": ProviderReferencesExportReader(),
        "people/provider_reputation_links": ProviderReputationLinksExportReader(),
    }
