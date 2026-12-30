"""Real SQLite to final package checks for operational selection and privacy."""

import sqlite3
from uuid import uuid4
from app.modules.exports.tests.test_b1_maintenance_projections import (
    _init_business_db,
    _seed_maintenance_fixture,
    _run_package,
    _TS,
    _SPACE_ID,
)
from app.modules.exports.domain.models import DisclosureOptions
from app.modules.exports.infrastructure.runtime_factory import (
    build_runtime_registry,
    SQLiteExportCountEstimator,
)


def seed(db):
    task, draft, report, area = (str(uuid4()) for _ in range(4))
    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO tasks (id,title,status,priority,is_all_day,due_at_utc,due_timezone,related_entity_type,related_entity_id,related_label,created_at_utc,updated_at_utc,notes) VALUES (?,'Walkthrough','open','normal',1,'2026-06-14T15:00:00Z','Asia/Tokyo','communication',?,'SECRET',?,?,'PRIVATE')",
            (task, draft, _TS, _TS),
        )
        c.execute(
            "INSERT INTO task_reminders (id,task_id,remind_at_utc,status,created_at_utc) VALUES (?,?,?,'pending',?)",
            (str(uuid4()), task, _TS, _TS),
        )
        c.execute(
            "INSERT INTO communications (id,direction,channel,subject,body,occurred_at_utc,occurred_timezone,status,created_at,updated_at,revision) VALUES (?,'outbound','email','SECRET','Body',?,'UTC','draft',?,?,1)",
            (draft, _TS, _TS, _TS),
        )
        for kind in ("task", "intake_source"):
            c.execute(
                "INSERT INTO communication_links(id,communication_id,entity_type,entity_id) VALUES (?,?,?,?)",
                (str(uuid4()), draft, kind, task),
            )
        c.execute(
            "INSERT INTO condition_reports(id,lease_id,space_id,report_kind,status,walkthrough_on,conducted_by,tenant_presence,created_at,updated_at) VALUES (?,?,?,'pre_move_in','draft','2026-06-15','Agent','present',?,?)",
            (report, str(uuid4()), _SPACE_ID, _TS, _TS),
        )
        c.execute(
            "INSERT INTO condition_areas(id,condition_report_id,display_name,normalized_name,sort_order) VALUES (?,?,'Room','room',1)",
            (area, report),
        )
        c.execute(
            "INSERT INTO condition_observations(id,condition_area_id,item_name,normalized_name,condition_state,observed_on,is_completed,sort_order,use_prior_evidence) VALUES (?,?,'Wall','wall','good','2026-06-15',0,1,0)",
            (str(uuid4()), area),
        )
    return draft


def test_operational_package(tmp_path):
    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    draft = seed(db)
    reg, _ = build_runtime_registry()
    keys = [
        k
        for cat in ("inspections", "tasks", "communications", "owners", "reviews")
        for k in reg.expand_category(cat)
    ]
    assert len(keys) == 14
    for drafts, content in [(False, True), (True, False), (True, True)]:
        opts = DisclosureOptions(
            include_unsent_communication_drafts=drafts, include_communication_content=content
        )
        estimates = SQLiteExportCountEstimator(db).estimate_counts(
            [reg.get(k).descriptor for k in keys],
            read_blocked_modules=frozenset(),
            disclosures=opts,
        )
        assert estimates.counts_by_dataset["communications/links"] == int(drafts)
        op, files, _ = _run_package(tmp_path, db, reg, keys, disclosures=opts)
        assert op.lifecycle_state == "complete", files.keys()
        task = files["tasks/tasks.csv"][0]
        assert task["due_on"] == "2026-06-15"
        assert task["related_id"] == (draft if drafts else "")
        assert not task["related_label"] and not task["notes"]
        assert files["inspections/observations.csv"][0]["is_completed"] == "FALSE"
        assert len(files["communications/links.csv"]) == int(drafts)
        messages = files["communications/communications.csv"]
        assert len(messages) == int(drafts)
        if drafts:
            assert messages[0]["subject"] == ("SECRET" if content else "")
    _, files, _ = _run_package(tmp_path, db, reg, ["tasks/reminders", "inspections/observations"])
    assert files["tasks/tasks.csv"][0]["due_on"] == ""
    assert files["inspections/reports.csv"][0]["conducted_by"] == ""


def test_latest_review_and_concern_withheld_origin(tmp_path):
    from app.modules.exports.tests.test_b1_maintenance_projections import _PROP_ID, _TENANT_PARTY_ID

    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    draft = seed(db)
    with sqlite3.connect(db) as conn:
        for note in ("Old", "Latest"):
            conn.execute(
                """INSERT INTO operator_coverage_reviews
            (id,subject_kind,subject_id,area,time_zone,evidence_revision,basis,reason,idempotency_key,request_fingerprint,request_json,result_json,correlation_id,created_at)
            VALUES (?,'property',?,'maintenance','UTC',?,'acknowledged',?,?,?,'{}','{}',?,?)""",
                (str(uuid4()), _PROP_ID, "a" * 64, note, str(uuid4()), "b" * 64, str(uuid4()), _TS),
            )
        conn.execute(
            """INSERT INTO owner_concerns
        (id,owner_party_id,owner_display_name_snapshot,property_id,property_display_name_snapshot,originating_communication_id,concern_type,summary,description,priority,status,raised_at_utc,property_timezone_snapshot,recorded_at_utc,updated_at_utc,idempotency_key,request_fingerprint)
        VALUES (?,?,'Owner',?,'Rental',?,'general_rental','Repair','Private','normal','open',?,'UTC',?,?,?,?)""",
            (
                str(uuid4()),
                _TENANT_PARTY_ID,
                _PROP_ID,
                draft,
                _TS,
                _TS,
                _TS,
                str(uuid4()),
                "c" * 64,
            ),
        )
        conn.execute("UPDATE tasks SET deleted_at_utc=?", (_TS,))
    reg, _ = build_runtime_registry()
    _, files, _ = _run_package(
        tmp_path,
        db,
        reg,
        ["reviews/information_reviews", "owners/concerns", "tasks/reminders"],
        disclosures=DisclosureOptions(include_private_notes=True),
        read_blocked_modules=frozenset({"communications", "portfolio", "parties"}),
    )
    assert [r["reason"] for r in files["reviews/information_reviews.csv"]] == ["Latest"]
    assert files["tasks/reminders.csv"] == []
    concern = files["owners/concerns.csv"][0]
    assert not any(
        concern[f] for f in ("originating_communication_id", "owner_name", "property_name")
    )
