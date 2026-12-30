"""Match coverage's latest insertion per subject and area. No actor in this table."""

from app.modules.exports.application.operational_reader import OperationalReader


def _reviews(ctx):
    return """SELECT id review_id,subject_kind,subject_id,area,basis,reason,time_zone,next_review_on,NULL recorded_by_member_id
    FROM operator_coverage_reviews WHERE rowid IN (SELECT MAX(rowid) FROM operator_coverage_reviews GROUP BY subject_kind,subject_id,area)"""


def build_review_export_readers():
    return {
        "reviews/information_reviews": OperationalReader("reviews/information_reviews", _reviews)
    }
