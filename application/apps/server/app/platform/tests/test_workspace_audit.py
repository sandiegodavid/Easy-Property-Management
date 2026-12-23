"""Offline Operator workspace audit contracts."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest
from sqlalchemy.exc import OperationalError

from app import workspace_audit as cli
from app.modules.workspace.application.service import LocalConfig, WorkspaceService
from app.platform import product_migrations
from app.platform.migration_errors import MigrationSchemaError
from app.platform.sqlite_engine import create_sqlite_engine


INPUT_ERROR = 2


@pytest.fixture
def workspace(tmp_path):
    service = WorkspaceService(LocalConfig(tmp_path / "config.json", tmp_path / "snapshot #1"))
    service.initialize()
    return service.paths


def fingerprint(root: Path):
    return {
        file.relative_to(root): (
            file.stat().st_mtime_ns,
            hashlib.sha256(file.read_bytes()).digest(),
        )
        if file.is_file()
        else None
        for file in root.rglob("*")
    }


def test_snapshot_is_read_only_and_reports_both_scopes(workspace, capsys):
    before = fingerprint(workspace.root)
    assert cli.main([str(workspace.root)]) == 0
    output = capsys.readouterr().out
    assert "Finance" in output and "0 skipped" in output
    assert cli.main(["--json", str(workspace.database)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "passed"
    assert {c["name"] for c in report["checks"] if c["status"] == "skipped"} == {
        "manifest",
        "local_content",
    }
    engine = create_sqlite_engine(workspace.database, snapshot=True)
    try:
        with engine.connect() as conn, pytest.raises(OperationalError, match="readonly"):
            conn.exec_driver_sql("DELETE FROM workspace_metadata")
    finally:
        engine.dispose()
    assert fingerprint(workspace.root) == before


def test_schema_failure_skips_dependent_checks(workspace, capsys):
    with closing(sqlite3.connect(workspace.database)) as db:
        db.execute("DROP TRIGGER intake_source_operations_no_update")
    assert cli.main([str(workspace.root), "--json"]) == 1
    checks = json.loads(capsys.readouterr().out)["checks"]
    assert checks[-2]["name"] == "schema"
    assert checks[-1]["status"] == "skipped"


def test_module_failures_are_independent_and_sanitized(workspace, monkeypatch, capsys):
    def invalid(_connection):
        raise MigrationSchemaError("sensitive record value")

    monkeypatch.setattr(product_migrations, "validate_finance_data", invalid)
    monkeypatch.setattr(product_migrations, "validate_vendor_all_data", invalid)
    assert cli.main([str(workspace.root), "--json"]) == 1
    output = capsys.readouterr()
    assert "sensitive" not in output.out + output.err
    results = {c["name"]: c["status"] for c in json.loads(output.out)["checks"]}
    assert results["vendors"] == results["finance"] == "failed"
    assert results["operator_coverage"] == "passed"


def test_missing_corrupt_and_live_inputs_fail_closed(tmp_path, capsys):
    path = tmp_path / "private-name.sqlite"
    for state in ("missing", "invalid", "-wal", "-shm", "-journal"):
        if state == "invalid":
            path.write_bytes(b"private-name")
        if state.startswith("-"):
            sidecar = Path(str(path) + state)
            sidecar.touch()
        assert cli.main([str(path), "--json"]) == INPUT_ERROR
        output = capsys.readouterr().out
        assert "private-name" not in output
        report = json.loads(output)
        assert report["status"] == "error"
        if state == "missing":
            assert not path.exists()
        if state.startswith("-"):
            assert report["checks"][0]["reason"] == "use_standalone_snapshot"
            sidecar.unlink()


def test_manifest_and_orphaned_files(workspace):
    manifest = json.loads(workspace.manifest.read_text())
    manifest["workspaceId"] = "different"
    workspace.manifest.write_text(json.dumps(manifest))
    folder = workspace.files / "managed"
    folder.mkdir(exist_ok=True)
    (folder / ("a" * 64)).touch()
    reasons = {c.reason for c in cli.audit(workspace.root)}
    assert {"identity_mismatch", "orphaned"} <= reasons


def test_local_content_digest_missing_and_symlink(tmp_path):
    digest = hashlib.sha256(b"file").hexdigest()
    expected = {(digest, 4)}
    folder = tmp_path / "files" / "managed"
    assert cli._verify_content(tmp_path, {f"managed/{digest}"}, expected).reason == "missing"
    assert not folder.exists()
    folder.mkdir(parents=True)
    file = folder / digest
    file.write_bytes(b"file")
    assert cli._verify_content(tmp_path, {f"managed/{digest}"}, expected).status == "passed"
    file.write_bytes(b"edit")
    assert (
        cli._verify_content(tmp_path, {f"managed/{digest}"}, expected).reason
        == "hash_or_size_mismatch"
    )
    file.unlink()
    file.symlink_to(tmp_path / "unrelated")
    assert cli._verify_content(tmp_path, {f"managed/{digest}"}, expected).status == "failed"


def test_foreign_key_failure(workspace):
    with closing(sqlite3.connect(workspace.database)) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute(
            "INSERT INTO rent_receipt_allocations"
            "(id,receipt_id,expectation_id,amount_minor,created_at) "
            "VALUES('a','missing','missing',1,'now')"
        )
        db.commit()
    assert cli.Check("foreign_keys", "failed", "broken_reference") in cli.audit(workspace.database)


def test_missing_local_content_reported(tmp_path):
    class Locations:
        def exec_driver_sql(self, _query):
            return [("local", "missing", "b" * 64, 2)]

    checks = cli._attachments(Locations(), tmp_path)
    assert cli.Check("attachments", "failed", "missing_or_quarantined") in checks
    assert cli.Check("local_content", "failed", "missing") in checks


def test_attachment_row_missing_provider_raises_contract_error(tmp_path):
    class ThreeColumnLocations:
        def exec_driver_sql(self, _query):
            return [("available", "b" * 64, 2)]

    with pytest.raises(ValueError):
        cli._attachments(ThreeColumnLocations(), tmp_path)

    class UnknownProviderLocations:
        def exec_driver_sql(self, _query):
            return [(None, "available", "b" * 64, 2)]

    with pytest.raises(ValueError, match="Unsupported file storage provider"):
        cli._attachments(UnknownProviderLocations(), tmp_path)


def test_flat_hosted_snapshot_and_ambiguous_layout(workspace):
    flat = workspace.root / "property-management.sqlite"
    workspace.database.rename(flat)
    assert all(check.status == "passed" for check in cli.audit(workspace.root))
    workspace.database.touch()
    assert cli.audit(workspace.root)[0].reason == "ambiguous_database"


def test_manifest_access_error_preserves_other_results(workspace, monkeypatch, capsys):
    baseline = {c.name for c in cli.audit(workspace.root)} - {"identity"}
    read = Path.read_text

    def denied(path, *args, **kwargs):
        if path == workspace.manifest:
            raise PermissionError("private")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    assert cli.main([str(workspace.root), "--json"]) == INPUT_ERROR
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "error"
    results = {check["name"]: check["status"] for check in report["checks"]}
    assert results.pop("manifest") == "error"
    assert results == dict.fromkeys(baseline, "passed")


def test_quarantined_local_objects_do_not_mask_digest_failure(tmp_path):
    folder = tmp_path / "files" / "managed"
    folder.mkdir(parents=True)
    (folder / ("b" * 64)).write_bytes(b"x")
    (folder / ("c" * 64)).write_bytes(b"x")

    class Locations:
        def exec_driver_sql(self, _query):
            return [
                ("local", "quarantined", "b" * 64, 1),
                ("local", "available", "c" * 64, 1),
                ("local", "missing", "d" * 64, 1),
            ]

    checks = cli._attachments(Locations(), tmp_path)
    assert cli.Check("attachments", "failed", "missing_or_quarantined") in checks
    assert cli.Check("local_content", "failed", "missing, hash_or_size_mismatch") in checks


def test_local_access_error_and_integrity_exit_codes(workspace, monkeypatch, capsys):
    folder = workspace.files / "managed"
    folder.mkdir(exist_ok=True)
    digest = hashlib.sha256(b"original").hexdigest()
    (folder / digest).write_bytes(b"modified")
    original = cli._attachments

    class Locations:
        def exec_driver_sql(self, _query):
            return [("local", "available", digest, 8)]

    monkeypatch.setattr(cli, "_attachments", lambda _conn, root: original(Locations(), root))
    assert cli.main([str(workspace.root), "--json"]) == 1
    assert "hash_or_size_mismatch" in capsys.readouterr().out
    iterdir = Path.iterdir

    def denied(path):
        if path == folder:
            raise PermissionError("private")
        return iterdir(path)

    monkeypatch.setattr(Path, "iterdir", denied)
    assert cli.main([str(workspace.root), "--json"]) == INPUT_ERROR
    report = json.loads(capsys.readouterr().out)
    assert report["checks"][-1] == {
        "name": "local_content",
        "status": "error",
        "reason": "file_provider_unavailable",
    }
