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

    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    draft = seed(db)
    revision = seed_reviews_and_concern(db, draft)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE tasks SET deleted_at_utc=?", (_TS,))
    reg, _ = build_runtime_registry()
    _, files, _ = _run_package(
        tmp_path,
        db,
        reg,
        ["reviews/information_reviews", "owners/concerns", "tasks/reminders"],
        disclosures=DisclosureOptions(include_private_notes=True),
        read_blocked_modules=frozenset({"communications", "parties"}),
    )
    assert [r["reason"] for r in files["reviews/information_reviews.csv"]] == ["Latest"]
    assert files["tasks/reminders.csv"] == []
    concern = files["owners/concerns.csv"][0]
    assert not any(concern[f] for f in ("originating_communication_id", "owner_name"))
    for evidence, due in [(revision, "2026-06-20"), ("0" * 64, None)]:
        with sqlite3.connect(db) as conn:
            conn.execute(
                """INSERT INTO operator_coverage_reviews SELECT ?,subject_kind,subject_id,area,time_zone,?,basis,reason,?,?,request_fingerprint,request_json,result_json,?,created_at FROM operator_coverage_reviews ORDER BY rowid DESC LIMIT 1""",
                (str(uuid4()), evidence, due, str(uuid4()), str(uuid4())),
            )
        _, files, _ = _run_package(tmp_path, db, reg, ["reviews/information_reviews"])
        assert files["reviews/information_reviews.csv"] == []


def test_prepaid_check_visibility(tmp_path):
    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    seed(db)
    check = str(uuid4())
    with sqlite3.connect(db) as conn:
        conn.execute(
            """INSERT INTO prepaid_checks(id,expectation_id,lease_id,payer_party_id,received_on,check_dated_on,amount_minor,currency_code,status,created_at,updated_at)
        VALUES (?,?,?,?,'2026-06-10','2026-06-11',30000,'USD','scheduled',?,?)""",
            (check, str(uuid4()), str(uuid4()), str(uuid4()), _TS, _TS),
        )
        conn.execute(
            "UPDATE tasks SET related_entity_type='prepaid_check',related_entity_id=?", (check,)
        )
    reg, _ = build_runtime_registry()
    for blocked, replaced in [(False, False), (True, False), (False, True)]:
        if replaced:
            with sqlite3.connect(db) as conn:
                conn.execute(
                    "UPDATE prepaid_checks SET status='replaced',voided_at=?,void_reason='test',replaced_by_prepaid_check_id=?,replacement_reason='test'",
                    (_TS, str(uuid4())),
                )
        _, files, _ = _run_package(
            tmp_path,
            db,
            reg,
            ["tasks/tasks"],
            read_blocked_modules=frozenset({"finance"} if blocked else set()),
        )
        task = files["tasks/tasks.csv"][0]
        assert task["related_id"] == ("" if blocked or replaced else check)
        assert not task["related_label"]


def test_acknowledgment_participant(tmp_path):
    from app.modules.inspections.infrastructure.export_readers import (
        build_inspection_export_readers,
    )
    from app.modules.exports.application.ports import DatasetReadScope, SnapshotContext
    from app.modules.exports.domain.models import SelectionOrigin
    from app.modules.exports.domain.formatting import ExportSerializationError
    from sqlalchemy import create_engine
    import pytest

    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    seed(db)
    participant = str(uuid4())
    with sqlite3.connect(db) as conn:
        report, lease = conn.execute("SELECT id,lease_id FROM condition_reports").fetchone()
        conn.execute(
            "INSERT INTO condition_report_acknowledgments(id,condition_report_id,lease_participant_id,status) VALUES (?,?,?,'pending')",
            (str(uuid4()), report, participant),
        )
    key = "inspections/acknowledgments"
    reader = build_inspection_export_readers()[key]
    scope = DatasetReadScope(key, SelectionOrigin.SELECTED)
    engine = create_engine(f"sqlite:///{db}")

    def read(blocked=False):
        ctx = SnapshotContext(
            "ws", "1", _TS, "1.0", DisclosureOptions(), frozenset({"leases"} if blocked else set())
        )
        with engine.connect() as session:
            return list(reader.read_batches(session, ctx, scope))

    with pytest.raises(ExportSerializationError, match="missing_required_reference"):
        read()
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO lease_participants(id,lease_id,tenant_party_id,participant_role,starts_on,ends_on,created_at,updated_at) VALUES (?,?,?,'primary_tenant','2025-01-01','2025-02-01',?,?)",
            (participant, str(uuid4()), str(uuid4()), _TS, _TS),
        )
    with pytest.raises(ExportSerializationError, match="missing_required_reference"):
        read()
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE lease_participants SET lease_id=?", (lease,))
    assert read()[0].rows[0]["participant_id"] == participant
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE lease_participants RENAME TO blocked_participants")
    assert read(True)[0].rows[0]["participant_id"] == participant
    engine.dispose()


def seed_reviews_and_concern(db, draft):
    from app.modules.exports.tests.test_b1_maintenance_projections import _PROP_ID, _TENANT_PARTY_ID
    from sqlalchemy import create_engine
    from app.bootstrap.operator_coverage import compose_coverage_sources
    from app.platform.coverage import CoverageSubject
    from app.modules.exports.tests.test_b1_maintenance_projections import _AS_OF_DT

    engine = create_engine(f"sqlite:///{db}")
    with engine.connect() as session:
        revision = (
            compose_coverage_sources()
            .facts(session, CoverageSubject("property", _PROP_ID), "maintenance", as_of=_AS_OF_DT)
            .revision
        )
    engine.dispose()
    with sqlite3.connect(db) as conn:
        for note in ("Old", "Latest"):
            conn.execute(
                """INSERT INTO operator_coverage_reviews
            (id,subject_kind,subject_id,area,time_zone,evidence_revision,basis,reason,idempotency_key,request_fingerprint,request_json,result_json,correlation_id,created_at)
            VALUES (?,'property',?,'maintenance','UTC',?,'acknowledged',?,?,?,'{}','{}',?,?)""",
                (str(uuid4()), _PROP_ID, revision, note, str(uuid4()), "b" * 64, str(uuid4()), _TS),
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
    return revision
