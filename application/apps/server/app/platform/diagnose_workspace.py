"""Read-only workspace schema and data-integrity diagnostic CLI.

Copies the target SQLite database via SQLite's online backup API from a
read-only connection into a temporary directory so diagnostics never lock or
mutate a live workspace database.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from sqlalchemy import text

from app.platform.module_integrity import (
    diagnose_command_recovery,
    diagnose_finance_prepaid_checks,
)
from app.platform.product_migrations import (
    ProductSchemaError,
    current_revision,
    validate_latest_schema,
)
from app.platform.sqlite_engine import create_sqlite_engine


def _copy_readonly(source: Path, destination: Path) -> None:
    if not source.is_file():
        raise FileNotFoundError(f"Database file was not found: {source}")
    src_conn = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    try:
        dst_conn = sqlite3.connect(destination)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _cause_chain(error: BaseException) -> list[str]:
    chain: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(f"{type(current).__name__}: {current}")
        current = current.__cause__
    return chain


def diagnose_database(database_path: Path) -> dict[str, object]:
    """Run read-only schema and data-integrity diagnostics on a workspace SQLite file."""
    with TemporaryDirectory(prefix="epm-diagnose-") as tmpdir:
        copy_path = Path(tmpdir) / "workspace.sqlite"
        _copy_readonly(database_path, copy_path)
        try:
            validate_latest_schema(copy_path)
            return {
                "status": "ok",
                "database": str(database_path),
                "revision": current_revision(),
            }
        except ProductSchemaError as error:
            findings: list[dict[str, object]] = []
            engine = create_sqlite_engine(copy_path)
            try:
                with engine.connect() as connection:
                    revisions = (
                        connection.execute(text("SELECT version_num FROM alembic_version"))
                        .scalars()
                        .all()
                    )
                    if revisions != [current_revision()]:
                        findings.append(
                            {
                                "validator": "alembic_version",
                                "expected": current_revision(),
                                "actual": revisions,
                            }
                        )
                    findings.extend(
                        item.to_dict() for item in diagnose_command_recovery(connection)
                    )
                    findings.extend(
                        item.to_dict() for item in diagnose_finance_prepaid_checks(connection)
                    )
            finally:
                engine.dispose()
            return {
                "status": "invalid",
                "database": str(database_path),
                "error": str(error),
                "causes": _cause_chain(error),
                "findings": findings,
            }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to property-management.sqlite")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)
    report = diagnose_database(args.database)
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["status"] == "ok":
        print(f"OK: {report['database']} passed schema validation (revision {report['revision']}).")
    else:
        print(f"INVALID: {report['error']}")
        for cause in report["causes"]:
            print(f"  cause: {cause}")
        for finding in report["findings"]:
            print(f"  finding: {json.dumps(finding)}")
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
