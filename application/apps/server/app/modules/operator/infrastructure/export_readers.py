"""Module-owned DATA-004 CSV export projection reader for referenced workspace members."""

from __future__ import annotations

from collections.abc import Iterator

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


class WorkspaceMembersExportReader:
    """Streams ONLY referenced portable workspace member profiles (never a full login roster)."""

    @property
    def owning_module(self) -> str:
        return "operator"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        assert_modules_readable(context, ("operator",))
        # References-only dataset: NEVER dump unreferenced members or join live identity tables.
        if not scope.is_required_only or not scope.required_keys:
            return
        ids = sorted(key[0] for key in scope.required_keys)
        chunk_size = min(DEFAULT_ID_CHUNK_SIZE, max(1, context.max_batch_rows))
        stmt = text(
            "SELECT member_id, display_name, status_label, archived_at "
            "FROM workspace_member_profiles "
            "WHERE member_id IN :ids ORDER BY member_id ASC"
        ).bindparams(bindparam("ids", expanding=True))
        for chunk in chunked_ids(ids, chunk_size):
            rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
            projected = [
                {
                    "member_id": str(row["member_id"]),
                    "display_name": str(row["display_name"]),
                    "status": str(row["status_label"]),
                    "archived_at_utc": row["archived_at"],
                }
                for row in rows
            ]
            yield from yield_byte_bounded_batches(
                projected, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda _r: {}
            )


def build_operator_export_readers() -> dict[str, DatasetReaderPort]:
    """Return Milestone A Operator export dataset readers."""
    return {"people/workspace_members": WorkspaceMembersExportReader()}
