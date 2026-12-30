"""Release B mixed-scope qualification using the real worker, spool and ZIP reader."""

import io
from itertools import product
import sqlite3
import zipfile
from uuid import uuid4
import pytest
from app.modules.exports.domain.models import DisclosureOptions
from app.modules.exports.infrastructure.runtime_factory import build_runtime_registry
from app.modules.exports.tests.test_a14_release_a_qualification import _parse_csv_entry
from app.modules.exports.tests.test_b1_maintenance_projections import (
    _init_business_db,
    _seed_maintenance_fixture,
    _run_package,
    _TS,
)
from app.modules.exports.tests.test_b2_operations import seed
from app.modules.exports.tests.test_b3_documents import seed_files


def mixed_workspace(tmp_path):
    db = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db)
    seed(db)
    seed_files(db)
    return db


@pytest.mark.parametrize(
    ("notes", "providers", "content", "drafts"), list(product([False, True], repeat=4))
)
def test_every_available_dataset(tmp_path, notes, providers, content, drafts):
    db = mixed_workspace(tmp_path)
    registry, money = build_runtime_registry()
    keys = (
        [d.key for d in registry.descriptors() if d.selectable]
        if providers
        else list(registry.default_selection_keys())
    )
    opts = DisclosureOptions(
        include_private_notes=notes,
        include_provider_references=providers,
        include_communication_content=content,
        include_unsent_communication_drafts=drafts,
    )
    op, files, archive = _run_package(
        tmp_path, db, registry, keys, disclosures=opts, money_summary_builder=money
    )
    assert op.lifecycle_state == "complete", [
        (d.dataset_key, d.outcome_status) for d in op.datasets if d.outcome_status == "failed"
    ]
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        assert z.testzip() is None
        assert len(z.namelist()) == len(set(z.namelist()))
        assert b"Full records (Release B)" in z.read("README.txt")
        assert b"Not yet covered" not in z.read("README.txt")
        inventory = {r["dataset"]: r for r in files["export_summary.csv"]}
        for key in keys:
            desc = registry.get(key).descriptor
            headers, rows = _parse_csv_entry(z, desc.filename)
            assert headers == [f.name for f in desc.fields]
            assert rows == files[desc.filename]
            assert int(inventory[key]["row_count"]) == len(rows)
            assert len({tuple(row[k] for k in desc.row_key) for row in rows}) == len(rows)
            if desc.milestone == "B":
                order = [
                    tuple(int(row[k]) if k == "sort_order" else row[k] for k in desc.order_by)
                    for row in rows
                ]
                assert order == sorted(order)
        raw = b"".join(z.read(n) for n in z.namelist())
        assert b"never-open.pdf" not in raw
        assert b"SHOULD-NEVER-EXPORT-NOTICE-NOTES" not in raw
        for token in (b"Confidential.pdf", b"PRIVATE-"):
            assert (token in raw) == notes
        assert (b"SECRET" in raw) == (drafts and content)
        assert len(files["communications/communications.csv"]) == int(drafts)
        assert ("people/provider_references.csv" in files) == providers
    assert len(files["maintenance/issues.csv"]) == 3
    assert len(files["documents/files.csv"]) == 3
    assert len(files["money/financial_activity.csv"]) > 0


def test_finance_block_and_fresh_retry(tmp_path):
    db = mixed_workspace(tmp_path)
    registry, money = build_runtime_registry()
    keys = [
        "tasks/reminders",
        "documents/file_links",
        "maintenance/issue_expenses",
        "money/financial_activity",
    ]
    for blocked in (True, False):
        op, files, _ = _run_package(
            tmp_path,
            db,
            registry,
            keys,
            money_summary_builder=money,
            read_blocked_modules=frozenset({"finance"} if blocked else set()),
        )
        assert op.lifecycle_state == ("partial" if blocked else "complete")
        assert ("money/financial_activity.csv" in files) != blocked
        assert len(files["maintenance/issue_expenses.csv"]) == 2
        assert len(files["documents/files.csv"]) == 2
        assert len(files["tasks/tasks.csv"]) == 1
        assert "communications/communications.csv" not in files


@pytest.mark.parametrize(("units", "limit"), [(10, 5), (50, 15), (100, 30)])
def test_mixed_scale(tmp_path, monkeypatch, units, limit):
    from time import monotonic
    from sqlalchemy import event
    from app.modules.exports.infrastructure import snapshot_runner
    from app.modules.exports.tests import test_a14_release_a_qualification as core
    from app.modules.exports.tests.test_b1_maintenance_projections import _WS_ID, _ISSUE_1

    monkeypatch.setattr(core, "WS_ID", _WS_ID)
    db = tmp_path / "business.sqlite"
    core._seed_scaled_portfolio(db, unit_count=units)
    _seed_maintenance_fixture(db, insert_workspace_meta=False)
    seed(db)
    seed_files(db)
    with sqlite3.connect(db) as conn:
        conn.executemany(
            """INSERT INTO maintenance_work_journal_entries
        (id,issue_id,assignment_id,entry_kind,source_kind,occurred_at_utc,occurred_timezone,summary,idempotency_key,request_fingerprint,recorded_at_utc)
        VALUES (?,?,'b1000000-0000-4000-8000-000000000502','work_started','provider_report',?,'America/New_York',?,?,?,?)""",
            (
                (str(uuid4()), _ISSUE_1, _TS, f"Journal {i}", str(uuid4()), "c" * 64, _TS)
                for i in range(10 * units)
            ),
        )
    total = 0

    def count(*args):
        nonlocal total
        total += 1

    registry, money = build_runtime_registry()
    factory = snapshot_runner.create_sqlite_engine

    def measured_engine(*args, **kwargs):
        engine = factory(*args, **kwargs)
        event.listen(engine, "before_cursor_execute", count)
        return engine

    monkeypatch.setattr(snapshot_runner, "create_sqlite_engine", measured_engine)
    start = monotonic()
    op, files, _ = _run_package(
        tmp_path, db, registry, list(registry.default_selection_keys()), money_summary_builder=money
    )
    elapsed = monotonic() - start
    print(f"B4 {units} units, {total} SQL calls, {elapsed:.3f}s")
    assert op.lifecycle_state == "complete"
    assert len(files["maintenance/work_journal.csv"]) == units * 10 + 2
    assert len(files["leases/leases.csv"]) == units
    assert 0 < total < 150
    assert elapsed < limit


def test_empty_full_catalog(tmp_path):
    from app.modules.exports.tests.test_b1_maintenance_projections import _WS_ID

    db = _init_business_db(tmp_path)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO workspace_metadata (singleton,workspace_id,format_version,created_at) VALUES (1,?,1,?)",
            (_WS_ID, _TS),
        )
    registry, money = build_runtime_registry()
    keys = list(registry.default_selection_keys())
    op, files, _ = _run_package(tmp_path, db, registry, keys, money_summary_builder=money)
    assert op.lifecycle_state == "complete"
    with sqlite3.connect(db) as conn:
        defaults = conn.execute("SELECT COUNT(*) FROM provider_categories").fetchone()[0]
    assert {key: len(files[f"{key}.csv"]) for key in keys if files[f"{key}.csv"]} == {
        "people/provider_categories": defaults
    }
