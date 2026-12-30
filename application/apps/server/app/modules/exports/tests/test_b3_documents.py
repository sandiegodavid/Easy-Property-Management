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
                "INSERT INTO file_records VALUES (?,?, 'application/pdf',64,?,?)",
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
    assert set(rows) == {shared, other, unlinked}
    assert rows[shared]["availability_at_export"] == "missing"
    assert rows[other]["availability_at_export"] == "unknown"
    assert all(not r["original_filename"] and r["category"] == "document" for r in rows.values())
    links = files["documents/file_links.csv"]
    assert len(links) == 3 and all(r["entity_type"] == "maintenance_issue" for r in links)
    assert sum(bool(r["archived_at_utc"]) for r in links) == 2
    _, files, _ = _run_package(tmp_path, db, reg, ["documents/file_links"])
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
