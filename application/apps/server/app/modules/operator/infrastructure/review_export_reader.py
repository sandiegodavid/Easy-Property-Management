"""Export only the latest review when current coverage facts still support it."""

from app.modules.exports.application.reader_helpers import (
    assert_modules_readable,
    parse_as_of_utc,
    yield_byte_bounded_batches,
)
from app.modules.operator.application.coverage_models import coverage_view
from app.platform.coverage import CoverageSubject, MAX_COVERAGE_SUBJECTS

_SQL = """SELECT id review_id,subject_kind,subject_id,area,basis,reason,time_zone,next_review_on,NULL recorded_by_member_id,evidence_revision,created_at
    FROM operator_coverage_reviews WHERE rowid IN (SELECT MAX(rowid) FROM operator_coverage_reviews GROUP BY subject_kind,subject_id,area)
    ORDER BY subject_kind,subject_id,area,id"""


class ReviewReader:
    owning_module = "operator"

    def __init__(self, sources):
        self.sources = sources

    def current(self, connection, as_of, limit=MAX_COVERAGE_SUBJECTS):
        with connection.exec_driver_sql(_SQL) as result:
            for rows in result.mappings().partitions(min(limit, MAX_COVERAGE_SUBJECTS)):
                refs = [
                    (CoverageSubject(r["subject_kind"], r["subject_id"]), r["area"]) for r in rows
                ]
                facts = self.sources.facts_for_subjects(connection, refs, as_of=as_of)
                for ref, row in zip(refs, rows, strict=True):
                    if ref not in facts:
                        continue
                    view = coverage_view(ref[0], facts[ref], row, as_of)
                    if view["trigger"] is None:
                        yield {
                            k: v
                            for k, v in row.items()
                            if k not in ("evidence_revision", "created_at")
                        }

    def read_batches(self, connection, context, scope):
        from app.modules.exports.domain.contract_v1_operations import OPERATIONS_DATASETS_V1
        from itertools import batched

        desc = next(d for d in OPERATIONS_DATASETS_V1 if d.key == scope.dataset_key)
        assert_modules_readable(context, desc.required_modules)
        rows = self.current(connection, parse_as_of_utc(context.as_of_utc), context.max_batch_rows)
        for chunk in batched(rows, context.max_batch_rows):
            yield from yield_byte_bounded_batches(
                chunk, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda rows: {}
            )
