"""Populated Release B relationships with independently distinguishable private fields."""

from uuid import uuid4
from app.modules.exports.tests.test_b1_maintenance_projections import (
    _TS,
    _SPACE_ID,
    _PROV_A_ID,
    _TENANT_PARTY_ID,
)


def uid():
    return str(uuid4())


def messages(c, draft):
    recorded = uid()
    c.execute("UPDATE tasks SET related_label='TaskLabelOnly'")
    c.execute("UPDATE communications SET subject='DraftSubjectOnly', body='DraftBodyOnly'")
    for status in ("recorded", "discarded"):
        c.execute(
            """INSERT INTO communications (id,direction,channel,subject,body,occurred_at_utc,occurred_timezone,status,recorded_at,created_at,updated_at,revision)
        VALUES (?,'inbound','email',?,?,?,'UTC',?,?,?,?,1)""",
            (
                recorded if status == "recorded" else uid(),
                status + "SubjectOnly",
                status + "BodyOnly",
                _TS,
                status,
                _TS if status == "recorded" else None,
                _TS,
                _TS,
            ),
        )
    for parent in (recorded, draft):
        c.execute(
            """INSERT INTO communication_participants(id,communication_id,party_id,role,party_display_name_snapshot)
        VALUES (?,?,?,'sender','SnapshotOnly')""",
            (uid(), parent, _TENANT_PARTY_ID),
        )


def providers(c):
    c.execute(
        """INSERT INTO provider_profiles(party_id,selection_status,selection_reason,created_at,updated_at,revision,official_ids_json)
    VALUES (?,'preferred','Reliable',?,?,1,'[]')""",
        (_PROV_A_ID, _TS, _TS),
    )
    c.execute(
        """INSERT INTO provider_references(id,party_id,reference_name,relationship,notes,created_at,updated_at)
    VALUES (?,?,'RefNameOnly','Client','RefNotesOnly',?,?)""",
        (uid(), _PROV_A_ID, _TS, _TS),
    )
    c.execute(
        """INSERT INTO provider_reputation_links(id,party_id,source_kind,normalized_source_key,url,normalized_url,notes,created_at,updated_at)
    VALUES (?,?,'google','google','https://maps.google.com/LinkOnly','https://maps.google.com/linkonly','LinkNotesOnly',?,?)""",
        (uid(), _PROV_A_ID, _TS, _TS),
    )


def inspections(c):
    template, participant, post = uid(), uid(), uid()
    c.execute(
        """INSERT INTO condition_checklist_templates(id,display_name,normalized_name,applicability,created_at,updated_at)
    VALUES (?,'Home','home','any',?,?)""",
        (template, _TS, _TS),
    )
    c.execute(
        """INSERT INTO condition_checklist_template_items(id,template_id,area_display_name,area_normalized_name,item_name,item_normalized_name,sort_order,created_at)
    VALUES (?,?,'Hall','hall','Door','door',1,?)""",
        (uid(), template, _TS),
    )
    pre, lease = c.execute("SELECT id,lease_id FROM condition_reports").fetchone()
    c.execute(
        "INSERT INTO leases(id,lease_revision,space_id,lease_kind,status,contract_starts_on,occupancy_starts_on,executed_on,created_at,updated_at) VALUES (?,1,?,'residential','executed','2026-01-01','2026-01-01','2025-12-15',?,?)",
        (lease, _SPACE_ID, _TS, _TS),
    )
    c.execute(
        "INSERT INTO lease_participants(id,lease_id,tenant_party_id,participant_role,starts_on,created_at,updated_at) VALUES (?,?,?,'primary_tenant','2026-01-01',?,?)",
        (participant, lease, _TENANT_PARTY_ID, _TS, _TS),
    )
    c.execute("UPDATE condition_reports SET status='finalized',finalized_at=?", (_TS,))
    c.execute("UPDATE condition_observations SET is_completed=1,completed_at=?", (_TS,))
    obs = c.execute("SELECT id FROM condition_observations").fetchone()[0]
    c.execute(
        """INSERT INTO condition_reports(id,lease_id,space_id,report_kind,status,walkthrough_on,conducted_by,tenant_presence,created_at,updated_at,finalized_at)
    VALUES (?,?,?,'post_move_out','finalized','2026-06-17','Agent','present',?,?,?)""",
        (post, lease, _SPACE_ID, _TS, _TS, _TS),
    )
    c.execute(
        "INSERT INTO condition_report_acknowledgments(id,condition_report_id,lease_participant_id,status,acknowledged_on) VALUES (?,?,?,'acknowledged','2026-06-16')",
        (uid(), pre, participant),
    )
    for superseded in (_TS, None):
        c.execute(
            """INSERT INTO condition_comparisons(id,lease_id,pre_report_id,post_report_id,pre_observation_id,comparison_state,operator_notes,created_at,updated_at,superseded_at)
        VALUES (?,?,?,?,?,'not_comparable','Missing after',?,?,?)""",
            (uid(), lease, pre, post, obs, _TS, _TS, superseded),
        )


def check_sources(c, files, drafts):
    expected = {
        "inspections/templates": ("template_id", "SELECT id FROM condition_checklist_templates"),
        "inspections/template_items": (
            "item_id template_id",
            "SELECT id,template_id FROM condition_checklist_template_items",
        ),
        "inspections/acknowledgments": (
            "acknowledgment_id report_id participant_id",
            "SELECT id,condition_report_id,lease_participant_id FROM condition_report_acknowledgments",
        ),
        "inspections/comparisons": (
            "comparison_id pre_report_id post_report_id pre_observation_id",
            "SELECT id,pre_report_id,post_report_id,pre_observation_id FROM condition_comparisons WHERE superseded_at IS NULL",
        ),
        "owners/concerns": (
            "concern_id owner_party_id property_id",
            "SELECT id,owner_party_id,property_id FROM owner_concerns",
        ),
        "reviews/information_reviews": (
            "review_id subject_id",
            "SELECT id,subject_id FROM operator_coverage_reviews ORDER BY rowid DESC LIMIT 1",
        ),
        "communications/participants": (
            "participant_id communication_id party_id",
            "SELECT p.id,p.communication_id,p.party_id FROM communication_participants p JOIN communications c ON c.id=p.communication_id WHERE c.status='recorded'"
            + (" OR c.status='draft'" if drafts else ""),
        ),
    }
    for key, (fields, sql) in expected.items():
        ids = set(c.execute(sql))
        assert ids and ids == {tuple(r[k] for k in fields.split()) for r in files[key + ".csv"]}, (
            key
        )


def receive(conn, lease):
    receipt = uid()
    conn.execute(
        """INSERT INTO rent_receipts(id,lease_id,idempotency_key,received_on,amount_minor,currency_code,payment_method_kind,created_at)
    VALUES (?,?,?,'2026-06-15',99900,'USD','check',?)""",
        (receipt, lease, uid(), _TS),
    )
    return receipt
