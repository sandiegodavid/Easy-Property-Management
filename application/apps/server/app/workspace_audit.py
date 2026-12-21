"""Offline, read-only Operator workspace audit. Run with python -m app.workspace_audit."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sqlite3
import stat

from sqlalchemy.exc import SQLAlchemyError

from app.modules.files.application.errors import FileError
from app.modules.files.infrastructure.content_store import FilesystemContentStore, hash_regular_file
from app.modules.workspace.domain.models import WORKSPACE_FORMAT_VERSION, WorkspaceManifest
from app.platform.migration_errors import MigrationSchemaError
from app.platform.product_migrations import (
    ForeignKeyIntegrityError,
    tier2_validators,
    validate_tier1_structure,
)
from app.platform.sqlite_engine import create_sqlite_engine


MAX_MANIFEST_BYTES = 64 * 1024


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    reason: str = ""


def _database(path: Path) -> Path:
    path = path.absolute()
    if path.is_symlink():
        raise ValueError("symlink_input")
    if path.is_dir():
        nested = path / "database" / "property-management.sqlite"
        flat = path / "property-management.sqlite"
        if nested.exists() and flat.exists():
            raise ValueError("ambiguous_database")
        path = nested if nested.exists() else flat
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError("expected_regular_database")
    if not path.stat().st_size:
        raise ValueError("empty_database")
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("use_standalone_snapshot")
    return path


def _identity(connection, root: Path | None) -> Check:
    row = connection.exec_driver_sql(
        "SELECT workspace_id, format_version, created_at FROM workspace_metadata WHERE singleton=1"
    ).first()
    if not row or row[1] != WORKSPACE_FORMAT_VERSION:
        return Check("identity", "failed", "invalid_metadata")
    try:
        identity = WorkspaceManifest.from_dict(
            dict(
                workspaceId=row[0],
                formatVersion=row[1],
                createdAt=row[2],
                databasePath="database/property-management.sqlite",
            )
        )
    except ValueError:
        return Check("identity", "failed", "invalid_metadata")
    if root is None:
        return Check("manifest", "skipped", "database_only")
    return _manifest(root / "workspace.json", identity)


def _manifest(manifest: Path, identity: WorkspaceManifest) -> Check:
    try:
        metadata = manifest.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_MANIFEST_BYTES:
            return Check("manifest", "failed", "missing_or_invalid")
        if (
            WorkspaceManifest.from_dict(json.loads(manifest.read_text(encoding="utf-8")))
            != identity
        ):
            return Check("manifest", "failed", "identity_mismatch")
    except FileNotFoundError:
        return Check("manifest", "failed", "missing_or_invalid")
    except OSError:
        return Check("manifest", "error", "unreadable")
    except ValueError:
        return Check("manifest", "failed", "missing_or_invalid")
    return Check("identity", "passed")


_ATTACHMENT_ROW_WITH_PROVIDER = 4


def _attachments(connection, root: Path | None) -> list[Check]:
    rows = connection.exec_driver_sql("""
        SELECT DISTINCT storage_provider, storage_state, content_sha256, size_bytes
        FROM file_content_locations JOIN file_records ON file_records.id=file_id
    """)
    checks = []
    retained_local = set()
    available_local = set()
    has_r2 = False
    for row in rows:
        provider, state, digest, size = (
            row if len(row) == _ATTACHMENT_ROW_WITH_PROVIDER else ("local", *row)
        )
        if provider == "r2":
            has_r2 = True
        else:
            retained_local.add(f"managed/{digest}")
            if state == "available":
                available_local.add((digest, size))
        if state != "available" and not checks:
            checks.append(Check("attachments", "failed", "missing_or_quarantined"))
    if root is None:
        checks.append(Check("local_content", "skipped", "database_only"))
    else:
        checks.append(_verify_content(root, retained_local, available_local))
    if has_r2:
        checks.append(Check("r2_content", "skipped", "offline_r2_unverified"))
    return checks


def _verify_content(root: Path, retained: set[str], available: set[tuple[str, int]]) -> Check:
    store = FilesystemContentStore(root / "files")
    try:
        result = store.reconcile(retained)
        problems = [key for key in ("missing", "orphaned", "unverifiable") if result[key]]
        referenced = set(result["referenced"])
        for digest, size in available:
            key = f"managed/{digest}"
            if key in referenced and hash_regular_file(store.files_root / key) != (digest, size):
                problems.append("hash_or_size_mismatch")
                break
    except FileError as exc:
        status = "error" if exc.code == "file_provider_unavailable" else "failed"
        return Check("local_content", status, exc.code)
    except OSError:
        return Check("local_content", "error", "file_provider_unavailable")
    if problems:
        return Check("local_content", "failed", ", ".join(problems))
    return Check("local_content", "passed")


def _modules(connection, checks: list[Check], root: Path | None) -> None:
    for name, validate in tier2_validators(connection):
        try:
            validate()
        except MigrationSchemaError, ValueError:
            checks.append(Check(name, "failed", "data_integrity"))
        except Exception:
            # Never expose SQL parameters or record values in support output.
            checks.append(Check(name, "error", "validator_error"))
        else:
            checks.append(Check(name, "passed"))
    if any(c.name == "files" and c.status != "passed" for c in checks):
        checks.append(Check("attachments", "skipped", "invalid_metadata"))
    else:
        checks.extend(_attachments(connection, root))


def _validate(connection, checks: list[Check], root: Path | None) -> None:
    if connection.exec_driver_sql("PRAGMA integrity_check").all() != [("ok",)]:
        checks.append(Check("sqlite", "failed", "integrity_check"))
        checks.append(Check("schema", "skipped", "sqlite_failed"))
        return
    checks.append(Check("sqlite", "passed"))
    try:
        validate_tier1_structure(connection)
    except ForeignKeyIntegrityError:
        checks.append(Check("foreign_keys", "failed", "broken_reference"))
        checks.append(Check("schema", "skipped", "foreign_keys_failed"))
        return
    except MigrationSchemaError:
        checks.append(Check("schema", "failed", "incompatible_schema_or_foundation"))
        return
    checks.append(Check("schema_and_foreign_keys", "passed"))
    checks.append(_identity(connection, root))
    _modules(connection, checks, root)


def audit(path: Path) -> list[Check]:
    checks = []
    try:
        database = _database(path)
    except ValueError as exc:
        return [Check("input", "error", str(exc)), Check("validation", "skipped", "unsafe_input")]
    engine = create_sqlite_engine(database, snapshot=True)
    try:
        with engine.connect() as connection:
            _validate(connection, checks, path if path.is_dir() else None)
    except OSError, SQLAlchemyError, sqlite3.Error:
        checks.append(Check("snapshot", "error", "unreadable_or_invalid"))
    finally:
        engine.dispose()
    if not any(
        check.name == "schema_and_foreign_keys" and check.status == "passed" for check in checks
    ):
        checks.append(Check("modules_and_attachments", "skipped", "foundation_unverified"))
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Offline workspace directory or SQLite backup")
    parser.add_argument("--json", action="store_true", help="Print a JSON report")
    args = parser.parse_args(argv)
    try:
        checks = audit(args.snapshot)
    except Exception:
        checks = [
            Check("audit", "error", "incomplete"),
            Check("validation", "skipped", "audit_error"),
        ]
    statuses = {check.status for check in checks}
    status = "error" if "error" in statuses else "failed" if "failed" in statuses else "passed"
    if args.json:
        print(json.dumps({"status": status, "checks": [asdict(check) for check in checks]}))
    else:
        for check in checks:
            label = check.name.replace("_", " ").capitalize()
            reason = f" ({check.reason.replace('_', ' ')})" if check.reason else ""
            print(f"{check.status.upper():7} {label}{reason}")
        print(f"Workspace audit {status} ({sum(c.status == 'skipped' for c in checks)} skipped)")
    return {"passed": 0, "failed": 1, "error": 2}[status]


if __name__ == "__main__":
    raise SystemExit(main())
