"""Release B mixed-scope qualification using the real worker, spool and ZIP reader."""

import io
from app.modules.exports.tests import b4_fixtures as fixtures
from app.modules.exports.tests.test_b2_operations import seed_reviews_and_concern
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
    draft = seed(db)
    seed_files(db)
    with sqlite3.connect(db) as c:
        fixtures.messages(c, draft)
        fixtures.providers(c)
        fixtures.inspections(c)
    seed_reviews_and_concern(db, draft)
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
        verify_disclosures(raw, files, opts)
    with sqlite3.connect(db) as c:
        fixtures.check_sources(c, files, drafts)
    assert len(files["maintenance/issues.csv"]) == 3
    assert len(files["documents/files.csv"]) == 3
    assert len(files["money/financial_activity.csv"]) > 0


def test_finance_block_and_fresh_retry(tmp_path):
    db = mixed_workspace(tmp_path)
    registry, money = build_runtime_registry()
    keys = [
        "tasks/reminders",
        "tasks/tasks",
        "documents/file_links",
        "maintenance/issue_expenses",
        "money/financial_activity",
    ]
    from app.modules.exports.tests.test_b1_maintenance_projections import (
        _WS_ID,
        _BASE_MS,
        ExportsStore,
        application_root,
    )

    store_dir = tmp_path / "same-store"
    op, files, _ = _run_package(
        tmp_path,
        db,
        registry,
        keys,
        money_summary_builder=money,
        read_blocked_modules=frozenset({"finance"}),
        disclosures=DisclosureOptions(include_private_notes=True),
        store_dir=store_dir,
    )
    assert op.lifecycle_state == "partial" and any(op.disclosures.values())
    assert "money/financial_activity.csv" not in files
    assert len(files["maintenance/issue_expenses.csv"]) == 2
    assert len(files["documents/files.csv"]) == 2
    assert len(files["tasks/tasks.csv"]) == 1
    retry = [
        d.dataset_key
        for d in op.datasets
        if d.selection_origin == "selected" and d.outcome_status in {"failed", "skipped"}
    ]
    assert retry == ["money/financial_activity"]
    with sqlite3.connect(db) as conn:
        lease = conn.execute("SELECT id FROM leases").fetchone()[0]
        receipt = fixtures.receive(conn, lease)
    fresh, updated, _ = _run_package(
        tmp_path, db, registry, retry, money_summary_builder=money, store_dir=store_dir
    )
    assert fresh.lifecycle_state == "complete" and fresh.operation_id != op.operation_id
    assert not any(fresh.disclosures.values())
    assert not set(updated).intersection(k + ".csv" for k in keys[:-1])
    assert any(
        row["record_id"] == receipt and row["recorded_receipt_amount"] == "999.00"
        for row in updated["money/financial_activity.csv"]
    )
    store = ExportsStore(store_dir / "exports.sqlite", application_directory=application_root())
    try:
        original = store.get_operation(_WS_ID, op.operation_id, now_ms=_BASE_MS + 200)
        assert original.lifecycle_state == "partial" and original.datasets == op.datasets
        assert (
            store.get_operation(_WS_ID, fresh.operation_id, now_ms=_BASE_MS + 200).lifecycle_state
            == "complete"
        )
    finally:
        store.close()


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


def verify_disclosures(raw, files, opts):
    drafts = opts.include_unsent_communication_drafts
    content = opts.include_communication_content
    providers = opts.include_provider_references
    messages = files["communications/communications.csv"]
    assert sorted(r["status"] for r in messages) == (
        ["draft", "recorded"] if drafts else ["recorded"]
    )
    for marker in ("TaskLabelOnly", "SnapshotOnly", "discardedSubjectOnly", "discardedBodyOnly"):
        assert marker.encode() not in raw
    for status, prefix in (("recorded", "recorded"), ("draft", "Draft")):
        for field in ("subject", "body"):
            marker = prefix + field.title() + "Only"
            assert (marker.encode() in raw) == (content and (drafts or status == "recorded"))
            assert [r[field] for r in messages if r["status"] == status] == (
                [marker if content else ""] if drafts or status == "recorded" else []
            )
    for key, field, value, note in [
        ("references", "reference_name", "RefNameOnly", "RefNotesOnly"),
        ("reputation_links", "url", "https://maps.google.com/LinkOnly", "LinkNotesOnly"),
    ]:
        name = f"people/provider_{key}.csv"
        assert (name in files) == providers
        assert (value.encode() in raw) == providers
        assert (note.encode() in raw) == (providers and opts.include_private_notes)
        if providers:
            (row,) = files[name]
            assert row[field] == value
            assert row["notes"] == (note if opts.include_private_notes else "")


def test_two_active_generators_and_concurrent_writer(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Barrier
    from app.modules.exports.tests import test_a14_release_a_qualification as core
    from app.modules.exports.tests.test_b1_maintenance_projections import (
        FileHostCapacityManager,
        HostCapacityConfig,
        SQLiteSnapshotPort,
    )
    from app.modules.exports.application.worker_ports import ExportCapacityExhaustedError

    host = tmp_path / "host"
    host.mkdir(mode=0o700)
    capacity = FileHostCapacityManager(
        HostCapacityConfig(
            spool_dir=host,
            max_concurrent_generations=2,
            min_free_disk_bytes=1024,
            free_disk_probe=lambda p: 10**11,
        )
    )
    workspaces = {}
    stores = {}
    for name in ("first", "second"):
        ws = str(uuid4())
        monkeypatch.setattr(core, "WS_ID", ws)
        db = tmp_path / name / "business.sqlite"
        core._seed_scaled_portfolio(db, unit_count=5)
        _seed_maintenance_fixture(db, insert_workspace_meta=False)
        seed(db)
        seed_files(db)
        workspaces[db] = ws
        # Initialize the two private stores before running workers concurrently.
        from app.modules.exports.tests.test_b1_maintenance_projections import (
            ExportsStore,
            application_root,
        )

        private = db.parent / "private"
        private.mkdir(mode=0o700)
        stores[db] = ExportsStore(
            private / "exports.sqlite", application_directory=application_root()
        )
    pinned = Barrier(3, timeout=15)
    written = Barrier(3, timeout=15)
    original = SQLiteSnapshotPort.open_pinned_snapshot

    @contextmanager
    def synchronize(self, *args, **kwargs):
        with original(self, *args, **kwargs) as handle:
            pinned.wait()
            written.wait()
            yield handle

    def export(db):
        reg, money = build_runtime_registry()
        return _run_package(
            db.parent,
            db,
            reg,
            list(reg.default_selection_keys()),
            money_summary_builder=money,
            host_capacity=capacity,
            workspace_id=workspaces[db],
            prepared_store=stores[db],
        )

    monkeypatch.setattr(SQLiteSnapshotPort, "open_pinned_snapshot", synchronize)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(export, db) for db in workspaces]
        for job in jobs:
            job.add_done_callback(lambda f: pinned.abort() if f.exception() else None)
        try:
            pinned.wait()
        except Exception:
            for job in jobs:
                if job.done() and job.exception():
                    raise job.exception()
            raise
        try:
            with pytest.raises(ExportCapacityExhaustedError):
                capacity.acquire_generation_slot()
            receipt = write_during_snapshot(next(iter(workspaces)))
        finally:
            written.wait()
        for job in jobs:
            op, files, archive = job.result()
            assert op.lifecycle_state == "complete"
            assert all(
                row["display_name"] != "Changed during export"
                for row in files["portfolio/properties.csv"]
            )
            assert all(
                row["contract_ends_on_exclusive"] == "2027-01-01"
                for row in files["leases/leases.csv"]
            )
            assert all(row["record_id"] != receipt for row in files["money/financial_activity.csv"])
            with zipfile.ZipFile(io.BytesIO(archive)) as z:
                assert b"Rent received: 7500.00" in z.read("README.txt")
    capacity.acquire_generation_slot().release()


def write_during_snapshot(db):
    from time import monotonic

    wal = db.with_name(db.name + "-wal")
    with sqlite3.connect(db, timeout=2) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        before = wal.stat().st_size
        lease = conn.execute("SELECT id FROM leases ORDER BY id LIMIT 1").fetchone()[0]
        start = monotonic()
        conn.execute(
            "UPDATE leases SET contract_ends_on='2027-02-01',lease_revision=lease_revision+1 WHERE id=?",
            (lease,),
        )
        conn.execute(
            "UPDATE properties SET display_name='Changed during export' WHERE id='10000000-0000-4000-8000-000000000001'"
        )
        receipt = fixtures.receive(conn, lease)
        conn.commit()
        latency = monotonic() - start
        growth = wal.stat().st_size - before
        print(f"Writer {latency * 1000:.2f} ms, WAL growth {growth} bytes, zero busy errors")
        assert growth > 0 and latency < 2
        assert (
            conn.execute("SELECT contract_ends_on FROM leases WHERE id=?", (lease,)).fetchone()[0]
            == "2027-02-01"
        )
        assert (
            conn.execute(
                "SELECT amount_minor FROM rent_receipts WHERE id=?", (receipt,)
            ).fetchone()[0]
            == 99900
        )
    return receipt
