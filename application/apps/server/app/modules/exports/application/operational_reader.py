"""Stream module-defined projections using the contract's field order and parent edges."""

from collections.abc import Callable
from dataclasses import dataclass
from app.modules.exports.application.ports import SnapshotContext
from app.modules.exports.application.reader_helpers import (
    assert_modules_readable,
    yield_byte_bounded_batches,
)
from app.modules.exports.domain.contract_v1_operations import OPERATIONS_DATASETS_V1
from app.modules.exports.domain.formatting import (
    ExportSerializationError,
    format_local_datetime_from_utc,
)
from app.modules.exports.domain.models import FieldKind

_CONTRACT = {d.key: d for d in OPERATIONS_DATASETS_V1}


def local(value, zone):
    return format_local_datetime_from_utc(value, zone) if value and zone else None


@dataclass(frozen=True)
class OperationalReader:
    key: str
    query: Callable[[SnapshotContext], str]
    local_fields: tuple[tuple[str, str, str], ...] = ()

    @property
    def owning_module(self):
        return _CONTRACT[self.key].owning_module

    def _references(self, rows):
        refs = {}
        for edge in _CONTRACT[self.key].expected_references:
            for row in rows:
                value = row[edge.column]
                if value is not None:
                    refs.setdefault(edge.target_dataset, set()).add((str(value),))
        return {key: frozenset(ids) for key, ids in refs.items()}

    def _project(self, raw):
        if raw.get("missing_parent"):
            raise ExportSerializationError(
                "missing_required_reference", "Missing operational parent."
            )
        row = dict(raw)
        for field, instant, zone in self.local_fields:
            row[field] = local(row[instant], row[zone])
        for field in _CONTRACT[self.key].fields:
            if field.kind == FieldKind.BOOL and row[field.name] is not None:
                row[field.name] = bool(row[field.name])
        return {f.name: row[f.name] for f in _CONTRACT[self.key].fields}

    @staticmethod
    def _warnings(rows):
        pairs = (
            ("space_id", "space_name"),
            ("property_id", "property_name"),
            ("owner_party_id", "owner_name"),
            ("party_id", "party_name"),
        )
        return tuple(
            "optional_enrichment_unavailable"
            for row in rows
            if any(label in row and row.get(key) and not row[label] for key, label in pairs)
        )

    def read_batches(self, connection, context, scope):
        desc = _CONTRACT[self.key]
        assert_modules_readable(context, desc.required_modules)
        if scope.is_required_only and not scope.required_keys:
            return
        sql = f"SELECT * FROM ({self.query(context)}) ORDER BY {', '.join(desc.order_by)}"
        with connection.exec_driver_sql(sql) as result:
            for rows in result.mappings().partitions(max(1, context.max_batch_rows)):
                projected = [
                    self._project(row)
                    for row in rows
                    if not scope.is_required_only or (row[desc.row_key[0]],) in scope.required_keys
                ]
                yield from yield_byte_bounded_batches(
                    projected,
                    max_batch_bytes=context.max_batch_bytes,
                    ref_extractor=self._references,
                    warning_extractor=self._warnings,
                )
