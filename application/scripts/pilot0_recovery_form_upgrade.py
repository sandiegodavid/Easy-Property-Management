"""Prepare a new database file for the Pilot 0 lease start correction upgrade."""

import argparse
from contextlib import closing
import hashlib
from pathlib import Path
import re
import sqlite3

from sqlalchemy.dialects.sqlite import dialect
from sqlalchemy.schema import CreateTable

from app.modules.operator.infrastructure.sqlalchemy_models import OperatorRecoveryModel
from app.platform.product_migrations import validate_latest_schema
from app.platform.sqlite_engine import _unicode_casefold


TABLE = "operator_recovery_records"
STAGING = "epm_recovery_records_upgrade"
NEW_KEY = "'lease.correct_start_date',"


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def normalized(sql):
    return re.sub(r"\s+", "", sql).replace(f'"{TABLE}"', TABLE).lower()


def assert_integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed.")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("SQLite foreign-key check failed.")


def schema_inventory(db):
    return db.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' "
        "AND NOT (type = 'table' AND name = ?) ORDER BY type, name",
        (TABLE,),
    ).fetchall()


def row_fingerprints(db):
    fingerprints = {}
    for (table,) in db.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    ):
        hashes = []
        for row in db.execute(f"SELECT * FROM {quoted(table)}"):
            hashes.append(hashlib.sha256(repr(row).encode()).digest())
        fingerprints[table] = (len(hashes), hashlib.sha256(b"".join(sorted(hashes))).digest())
    return fingerprints


def rebuild(db):
    target = str(CreateTable(OperatorRecoveryModel.__table__).compile(dialect=dialect()))
    if target.count(NEW_KEY) != 1:
        raise ValueError("The installed image lacks the expected target constraint.")
    source = db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name=?", (TABLE,))
    (current,) = source.fetchone()
    if normalized(current) == normalized(target):
        return "already_current"
    if normalized(current) != normalized(target.replace(NEW_KEY, "", 1)):
        raise ValueError("Recovery record table is outside the qualified source shape.")

    objects = db.execute(
        "SELECT sql FROM sqlite_schema WHERE tbl_name=? AND type IN ('index', 'trigger') "
        "AND sql IS NOT NULL ORDER BY type, name",
        (TABLE,),
    ).fetchall()
    columns = ", ".join(quoted(row[1]) for row in db.execute(f"PRAGMA table_info({TABLE})"))
    staging_sql = target.replace(f"CREATE TABLE {TABLE}", f"CREATE TABLE {STAGING}", 1)
    db.execute(staging_sql)
    db.execute(f"INSERT INTO {STAGING} (rowid, {columns}) SELECT rowid, {columns} FROM {TABLE}")
    check_rows = db.execute(
        f"SELECT 1 FROM (SELECT rowid, {columns} FROM {TABLE} "
        f"EXCEPT SELECT rowid, {columns} FROM {STAGING}) LIMIT 1"
    )
    if check_rows.fetchone() is not None:
        raise ValueError("Recovery records changed during the rebuild.")
    db.execute(f"DROP TABLE {TABLE}")
    db.execute(f"ALTER TABLE {STAGING} RENAME TO {TABLE}")
    for (sql,) in objects:
        db.execute(sql)
    return "upgraded"


def prepare(source: Path, destination: Path):
    if not source.is_file() or source.is_symlink() or not destination.parent.is_dir():
        raise ValueError("Provide an existing source database and destination directory.")
    with destination.open("xb"):
        destination.chmod(0o600)
    try:
        with (
            closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old,
            closing(sqlite3.connect(destination, isolation_level=None)) as db,
        ):
            old.backup(db)
            db.create_function("unicode_casefold", 1, _unicode_casefold, deterministic=True)
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("PRAGMA legacy_alter_table=ON")
            db.execute("BEGIN IMMEDIATE")
            assert_integrity(db)
            previous_schema = schema_inventory(db)
            previous_rows = row_fingerprints(db)
            outcome = rebuild(db)
            assert_integrity(db)
            if schema_inventory(db) != previous_schema or row_fingerprints(db) != previous_rows:
                raise ValueError("The upgrade changed unrelated schema or logical rows.")
            db.execute("COMMIT")
        validate_latest_schema(destination)
    except BaseException:
        destination.unlink()
        raise
    return outcome, sum(count for count, _ in previous_rows.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    outcome, rows = prepare(args.source, args.destination)
    print(f"{outcome} verified_rows={rows}")


if __name__ == "__main__":
    main()
