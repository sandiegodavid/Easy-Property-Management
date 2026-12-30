"""Module-owned DATA-004 CSV export projection reader for Tenants."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

from sqlalchemy import text

from app.modules.exports.application.ports import (
    DatasetBatch,
    DatasetReaderPort,
    DatasetReadScope,
    SnapshotContext,
)
from app.modules.exports.application.reader_helpers import (
    assert_modules_readable,
    yield_byte_bounded_batches,
)


class TenantsExportReader:
    """Streams people/tenants in party_id order without ever selecting official ID values."""

    @property
    def owning_module(self) -> str:
        return "tenants"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"people/parties": frozenset((str(item["party_id"]),) for item in batch)}

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("tenants", "parties"))
        batch_limit = max(1, context.max_batch_rows)
        # Never select official_ids_json text; evaluate presence boolean strictly inside SQL.
        base_sql = (
            "SELECT t.party_id, p.display_name, t.preferred_contact_method_id, t.do_not_contact, "
            "CASE WHEN json_array_length(t.official_ids_json) > 0 THEN 1 ELSE 0 END "
            "AS identification_recorded, "
            "t.archived_at, t.notes "
            "FROM tenant_profiles t JOIN parties p ON p.id = t.party_id"
        )
        last_pid: str | None = None
        while True:
            if last_pid is None:
                stmt = text(f"{base_sql} ORDER BY t.party_id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE t.party_id > :pid ORDER BY t.party_id ASC LIMIT :lim"
                )
                params = {"pid": last_pid, "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            last_pid = str(rows[-1]["party_id"])
            projected = [
                {
                    "party_id": str(row["party_id"]),
                    "display_name": str(row["display_name"]),
                    "preferred_contact_id": row["preferred_contact_method_id"],
                    "do_not_contact": bool(row["do_not_contact"]),
                    "identification_recorded": bool(row["identification_recorded"]),
                    "status": "archived" if row["archived_at"] is not None else "active",
                    "archived_at_utc": row["archived_at"],
                    "notes": row["notes"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


def build_tenants_export_readers() -> dict[str, DatasetReaderPort]:
    """Return Milestone A Tenants export dataset readers."""
    return {"people/tenants": TenantsExportReader()}
