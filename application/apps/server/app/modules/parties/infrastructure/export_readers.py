"""Module-owned DATA-004 CSV export projection readers for Parties & Contacts."""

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


class PartiesExportReader:
    """Streams people/parties (including roleless and archived parties) in party_id order."""

    @property
    def owning_module(self) -> str:
        return "parties"

    @staticmethod
    def _project(row: Mapping[str, object]) -> dict[str, object]:
        archived_at = row["archived_at"]
        return {
            "party_id": str(row["id"]),
            "party_kind": str(row["party_kind"]),
            "display_name": str(row["display_name"]),
            "status": "archived" if archived_at is not None else "active",
            "archived_at_utc": archived_at,
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("parties",))
        batch_limit = max(1, context.max_batch_rows)
        if scope.is_required_only:
            ids = sorted(key[0] for key in (scope.required_keys or ()))
            stmt = text(
                "SELECT id, party_kind, display_name, archived_at "
                "FROM parties WHERE id IN :ids ORDER BY id ASC"
            ).bindparams(bindparam("ids", expanding=True))
            for chunk in chunked_ids(ids, min(DEFAULT_ID_CHUNK_SIZE, batch_limit)):
                rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
                projected = [self._project(r) for r in rows]
                yield from yield_byte_bounded_batches(
                    projected, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda _r: {}
                )
            return

        last_id: str | None = None
        while True:
            if last_id is None:
                stmt = text(
                    "SELECT id, party_kind, display_name, archived_at "
                    "FROM parties ORDER BY id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    "SELECT id, party_kind, display_name, archived_at "
                    "FROM parties WHERE id > :last_id ORDER BY id ASC LIMIT :lim"
                )
                params = {"last_id": last_id, "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            last_id = str(rows[-1]["id"])
            projected = [self._project(r) for r in rows]
            yield from yield_byte_bounded_batches(
                projected, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda _r: {}
            )


class PartyContactsExportReader:
    """Streams people/party_contacts in (party_id, contact_id) order."""

    @property
    def owning_module(self) -> str:
        return "parties"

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
        assert_modules_readable(context, ("parties",))
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT c.id, c.party_id, p.display_name AS party_name, c.method_kind, c.label, "
            "c.display_value, c.extension, c.is_primary, c.status, c.archived_at "
            "FROM party_contact_methods c JOIN parties p ON p.id = c.party_id"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY c.party_id ASC, c.id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (c.party_id, c.id) > (:pid, :cid) "
                    "ORDER BY c.party_id ASC, c.id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "cid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["party_id"]), str(rows[-1]["id"]))
            projected = [
                {
                    "contact_id": str(row["id"]),
                    "party_id": str(row["party_id"]),
                    "party_name": row["party_name"],
                    "method_kind": str(row["method_kind"]),
                    "label": row["label"],
                    "display_value": str(row["display_value"]),
                    "extension": row["extension"],
                    "is_primary": bool(row["is_primary"]),
                    "status": str(row["status"]),
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


def build_parties_export_readers() -> dict[str, DatasetReaderPort]:
    """Return all Milestone A Parties export dataset readers."""
    return {
        "people/parties": PartiesExportReader(),
        "people/party_contacts": PartyContactsExportReader(),
    }
