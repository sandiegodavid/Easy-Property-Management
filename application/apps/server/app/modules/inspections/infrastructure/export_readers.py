"""Current condition records only. No evidence access."""

from app.modules.exports.application.operational_reader import OperationalReader


def _reports(ctx):
    label, join = (
        ("NULL", "")
        if "portfolio" in ctx.read_blocked_modules
        else ("s.display_name", "LEFT JOIN spaces s ON s.id=r.space_id")
    )
    return f"""SELECT r.id report_id,r.lease_id,r.space_id,{label} space_name,r.report_kind,r.status,r.walkthrough_on,r.conducted_by,r.tenant_presence,r.finalized_at finalized_at_utc,r.general_notes
    FROM condition_reports r {join} WHERE r.status IN ('draft','finalized')"""


_CURRENT = "(r.id IS NULL OR r.status IN ('draft','finalized'))"


def _acknowledgments(ctx):
    check = (
        "0"
        if "leases" in ctx.read_blocked_modules
        else """NOT EXISTS (
        SELECT 1 FROM lease_participants p WHERE p.id=a.lease_participant_id AND p.lease_id=r.lease_id)"""
    )
    return f"""SELECT a.id acknowledgment_id,a.condition_report_id report_id,a.lease_participant_id participant_id,a.status,a.acknowledged_on,a.notes,{check} missing_parent
    FROM condition_report_acknowledgments a LEFT JOIN condition_reports r ON r.id=a.condition_report_id WHERE {_CURRENT}"""


_QUERIES = {
    "templates": "SELECT id template_id,display_name,applicability,archived_at archived_at_utc,notes FROM condition_checklist_templates",
    "template_items": "SELECT id item_id,template_id,area_display_name area_name,item_name,sort_order FROM condition_checklist_template_items",
    "areas": f"""SELECT a.id area_id,a.condition_report_id report_id,a.display_name,a.sort_order,a.notes
 FROM condition_areas a LEFT JOIN condition_reports r ON r.id=a.condition_report_id WHERE {_CURRENT}""",
    "observations": f"""SELECT o.id observation_id,o.condition_area_id area_id,o.item_name,o.condition_state,o.cleanliness_state,o.observed_on,o.is_completed,o.completed_at completed_at_utc,o.sort_order,o.notes
 FROM condition_observations o LEFT JOIN condition_areas a ON a.id=o.condition_area_id
 LEFT JOIN condition_reports r ON r.id=a.condition_report_id WHERE {_CURRENT}""",
    "comparisons": """SELECT c.id comparison_id,c.lease_id,c.pre_report_id,c.post_report_id,c.pre_observation_id,c.post_observation_id,c.comparison_state,c.operator_notes,
 ((c.pre_observation_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM condition_observations o JOIN condition_areas a ON a.id=o.condition_area_id WHERE o.id=c.pre_observation_id AND a.condition_report_id=c.pre_report_id))
 OR (c.post_observation_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM condition_observations o JOIN condition_areas a ON a.id=o.condition_area_id WHERE o.id=c.post_observation_id AND a.condition_report_id=c.post_report_id))) missing_parent
 FROM condition_comparisons c WHERE c.superseded_at IS NULL""",
}


def build_inspection_export_readers():
    return {
        "inspections/acknowledgments": OperationalReader(
            "inspections/acknowledgments", _acknowledgments
        ),
        "inspections/reports": OperationalReader("inspections/reports", _reports),
        **{
            f"inspections/{name}": OperationalReader(f"inspections/{name}", lambda ctx, q=query: q)
            for name, query in _QUERIES.items()
        },
    }
