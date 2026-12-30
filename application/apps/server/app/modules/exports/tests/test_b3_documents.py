"""Check logical file selection, metadata-only access and minimal parent closure."""

import sqlite3
from uuid import uuid4
from sqlalchemy import create_engine
from app.modules.exports.tests.test_b1_maintenance_projections import (
    _init_business_db,
    _seed_maintenance_fixture,
    _run_package,
    _TS,
    _ISSUE_1,
)
from app.modules.exports.domain.models import DisclosureOptions, SelectionOrigin
from app.modules.exports.application.ports import DatasetReadScope, SnapshotContext
from app.modules.exports.infrastructure.runtime_factory import (
    build_runtime_registry,
    SQLiteExportCountEstimator,
    _operational_readers,
)


def seed_files(db):
    shared, other, private, unlinked = [str(uuid4()) for _ in range(4)]
    with sqlite3.connect(db) as c:
        for file in (shared, other, private, unlinked):
            c.execute(
                "INSERT INTO file_records VALUES (?,?, 'application/pdf;name=Confidential.pdf',64,?,?)",
                (file, "Confidential.pdf", "d" * 64, _TS),
            )
        c.execute(
            """INSERT INTO file_content_locations(file_id,storage_provider,storage_state,local_relative_path,integrity_check_state,verified_at)
        VALUES (?,'local','missing','never-open.pdf','verified','2026-06-15T12:00:00Z')""",
            (shared,),
        )
        for file in (shared, private):
            c.execute(
                "INSERT INTO file_links VALUES (?,?,'intake_source',?,'raw',?,NULL,NULL)",
                (str(uuid4()), file, str(uuid4()), _TS),
            )
        for file in (shared, other):
            c.execute(
                "INSERT INTO file_links VALUES (?,?,'maintenance_issue',?,'supporting_document',?,?,?)",
                (str(uuid4()), file, _ISSUE_1, _TS, _TS, "Archived"),
            )
        c.execute(
            "INSERT INTO file_links VALUES (?,?,'maintenance_issue',?,'issue_photo',?,NULL,NULL)",
            (str(uuid4()), shared, _ISSUE_1, _TS),
        )
    return shared, other, unlinked


def test_document_closure_and_names(tmp_path):
    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    shared, other, unlinked = seed_files(db)
    reg, _ = build_runtime_registry()
    keys = list(reg.expand_category("documents"))
    counts = SQLiteExportCountEstimator(db).estimate_counts(
        [reg.get(k).descriptor for k in keys], read_blocked_modules=frozenset()
    )
    assert counts.counts_by_dataset == {"documents/files": 3, "documents/file_links": 3}
    _, files, _ = _run_package(tmp_path, db, reg, keys)
    rows = {r["file_id"]: r for r in files["documents/files.csv"]}
    assert all(r["media_type"] == "application/pdf" for r in rows.values())
    assert set(rows) == {shared, other, unlinked}
    assert rows[shared]["availability_at_export"] == "missing"
    assert rows[other]["availability_at_export"] == "unknown"
    assert all(not r["original_filename"] and r["category"] == "document" for r in rows.values())
    links = files["documents/file_links.csv"]
    assert len(links) == 3 and all(r["entity_type"] == "maintenance_issue" for r in links)
    assert sum(bool(r["archived_at_utc"]) for r in links) == 2
    _, files, _ = _run_package(tmp_path, db, reg, ["documents/file_links"])
    assert all(
        r["media_type"] == "application/pdf" and not r["original_filename"]
        for r in files["documents/files.csv"]
    )
    assert {r["file_id"] for r in files["documents/files.csv"]} == {shared, other}
    _, files, _ = _run_package(
        tmp_path,
        db,
        reg,
        ["documents/files"],
        disclosures=DisclosureOptions(include_private_notes=True),
    )
    assert all(r["original_filename"] == "Confidential.pdf" for r in files["documents/files.csv"])


def test_no_storage_locators_hashes_or_blocked_targets(tmp_path):
    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    _, _, unlinked = seed_files(db)
    engine = create_engine(f"sqlite:///{db}")
    ctx = SnapshotContext("ws", "1", _TS, "1.0", DisclosureOptions(), frozenset({"maintenance"}))
    denied = []

    def authorize(action, table, column, *_):
        if action == sqlite3.SQLITE_READ and (
            column
            in {"content_sha256", "local_relative_path", "r2_object_key", "kek_id", "provider_etag"}
            or table.startswith(("maintenance_", "intake_"))
        ):
            denied.append((table, column))
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with engine.connect() as session:
        session.connection.driver_connection.set_authorizer(authorize)
        for key in ("documents/files", "documents/file_links"):
            reader = _operational_readers()[key]
            rows = [
                r
                for batch in reader.read_batches(
                    session, ctx, DatasetReadScope(key, SelectionOrigin.SELECTED)
                )
                for r in batch.rows
            ]
            assert [r["file_id"] for r in rows] == ([unlinked] if key == "documents/files" else [])
    engine.dispose()
    assert not denied


def test_financial_file_visibility(tmp_path, monkeypatch):
    from app.modules.exports.tests import test_a10_money_projections as money
    from app.modules.exports.tests.test_b1_maintenance_projections import _WS_ID

    db = tmp_path / "finance.sqlite"
    monkeypatch.setattr(money, "WS_ID", _WS_ID)
    money._seed_acceptance_fixtures_db(db)
    a, b, mixed = [str(uuid4()) for _ in range(3)]
    with sqlite3.connect(db) as c:
        c.execute("""UPDATE security_deposit_settlements SET status='draft',approved_at=NULL,
        receipt_total_minor=NULL,credit_total_minor=NULL,deduction_total_minor=NULL,refund_due_minor=NULL,tenant_owes_minor=NULL""")
        for file in (a, b, mixed):
            c.execute(
                "INSERT INTO file_records VALUES (?, 'private.pdf','application/pdf',1,?,?)",
                (file, "f" * 64, _TS),
            )
        for file, kind, target in [
            (a, "security_deposit_settlement", money.DEP_SET_1),
            (mixed, "security_deposit_deduction", money.DEP_DED_RENT),
            (b, "owner_rent_report", money.ORR_PENDING),
            (mixed, "owner_rent_report", money.ORR_VERIFIED),
        ]:
            c.execute(
                "INSERT INTO file_links VALUES (?,?,?,?,'supporting_document',?,NULL,NULL)",
                (str(uuid4()), file, kind, target, _TS),
            )
    reg, _ = build_runtime_registry()
    keys = list(reg.expand_category("documents"))

    def check(expected, blocked=frozenset()):
        counts = SQLiteExportCountEstimator(db).estimate_counts(
            [reg.get(k).descriptor for k in keys], read_blocked_modules=blocked
        )
        assert counts.counts_by_dataset["documents/file_links"] == len(expected)
        _, files, _ = _run_package(tmp_path, db, reg, keys, read_blocked_modules=blocked)
        assert {r["entity_id"] for r in files["documents/file_links.csv"]} == expected
        assert len(files["documents/files.csv"]) == counts.counts_by_dataset["documents/files"]

    check({money.ORR_VERIFIED})
    check(set(), frozenset({"finance"}))
    with sqlite3.connect(db) as c:
        c.execute(
            """UPDATE security_deposit_settlements SET status='approved',approved_at=?,
        receipt_total_minor=50000,credit_total_minor=1000,deduction_total_minor=12500,refund_due_minor=38500,tenant_owes_minor=0""",
            (_TS,),
        )
        c.execute(
            "UPDATE owner_rent_reports SET status='verified',verified_receipt_id=?,reviewed_at=?,review_note='Verified' WHERE id=?",
            (money.RR_1000, _TS, money.ORR_PENDING),
        )
    check({money.ORR_VERIFIED, money.ORR_PENDING, money.DEP_SET_1, money.DEP_DED_RENT})


def test_metadata_aggregates_links_once(tmp_path):
    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    seed_files(db)
    ctx = SnapshotContext("ws", "1", _TS, "1.0", DisclosureOptions())
    query = _operational_readers()["documents/files"].query(ctx)
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO file_records VALUES (?,'name.pdf','application/pdf',1,?,?)",
            ((str(uuid4()), "a" * 64, _TS) for _ in range(1000)),
        )
        conn.execute(
            "INSERT INTO file_links SELECT lower(hex(randomblob(16))),id,'maintenance_issue',?,'issue_photo',?,NULL,NULL FROM file_records WHERE original_name='name.pdf'",
            (_ISSUE_1, _TS),
        )
        plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + query)]
        assert sum(step.split()[:2] == ["SCAN", "l"] for step in plan) == 1
        assert conn.execute(f"SELECT count(*) FROM ({query})").fetchone()[0] == 1003
