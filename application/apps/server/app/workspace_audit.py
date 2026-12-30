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
from app.platform.hosted_schema import HostedSchemaError, validate_schema
from app.platform.migration_errors import MigrationSchemaError
from app.platform.product_migrations import (
    ForeignKeyIntegrityError,
    tier2_validators,
    validate_tier1_structure,
)
from app.platform.schema_resources import HostedStore, SchemaResourcesUnavailable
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


def _attachments(connection, root: Path | None) -> list[Check]:
    rows = connection.exec_driver_sql("""
        SELECT DISTINCT storage_provider, storage_state, content_sha256, size_bytes
        FROM file_content_locations JOIN file_records ON file_records.id=file_id
    """)
    checks = []
    retained_local = set()
    available_local = set()
    has_r2 = False
    for provider, state, digest, size in rows:
        if provider == "r2":
            has_r2 = True
        elif provider == "local":
            retained_local.add(f"managed/{digest}")
            if state == "available":
                available_local.add((digest, size))
        else:
            raise ValueError(f"Unsupported file storage provider in audit row: {provider!r}")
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


def _snapshot_file(path: Path) -> Path:
    path = path.absolute()
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError("expected_regular_database")
    if not path.stat().st_size:
        raise ValueError("empty_database")
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("use_standalone_snapshot")
    return path


def _read_business_workspace_id(path: Path) -> str | None:
    database = _database(path)
    engine = create_sqlite_engine(database, snapshot=True)
    try:
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT workspace_id FROM workspace_metadata WHERE singleton=1"
            ).first()
            return str(row[0]) if row else None
    finally:
        engine.dispose()


def _check_business_member_profiles(path: Path, access_meta: dict) -> Check | None:
    members = access_meta.get("members", {})
    database = _database(path)
    engine = create_sqlite_engine(database, snapshot=True)
    try:
        with engine.connect() as connection:
            profiles = {
                row["member_id"]: row["status_label"]
                for row in connection.exec_driver_sql(
                    "SELECT member_id, status_label FROM workspace_member_profiles"
                ).mappings()
            }
    finally:
        engine.dispose()
    for member_id, status_label in profiles.items():
        member = members.get(member_id)
        if status_label == "active" and (member is None or member["status"] != "active"):
            return Check("hosted_access_store", "failed", "member_profile_status_mismatch")
        if status_label == "former" and member is not None and member["status"] == "active":
            return Check("hosted_access_store", "failed", "member_profile_status_mismatch")
    for member_id, member in members.items():
        if member["status"] == "active" and member_id not in profiles:
            return Check("hosted_access_store", "failed", "missing_member_profile")
    return None


def _audit_hosted_access_store(
    access_db: Path,
    *,
    business_workspace_id: str,
    application_directory: Path,
) -> tuple[Check, dict | None]:
    try:
        snapshot = _snapshot_file(access_db)
    except ValueError as exc:
        return Check("hosted_access_store", "error", str(exc)), None
    engine = create_sqlite_engine(snapshot, snapshot=True)
    try:
        with engine.begin() as connection:
            validate_schema(
                connection,
                HostedStore.HOSTED_ACCESS,
                application_directory=application_directory,
            )
            meta = (
                connection.exec_driver_sql("SELECT * FROM main.access_meta WHERE id=1")
                .mappings()
                .one_or_none()
            )
            if meta is None:
                return Check("hosted_access_store", "failed", "missing_access_binding"), None
            if meta["workspace_id"] != business_workspace_id:
                return Check("hosted_access_store", "failed", "workspace_id_mismatch"), None
            receipt = connection.exec_driver_sql("""SELECT operation_id FROM main.access_receipts
                WHERE kind IN ('initialize_binding','apply_policy')
                ORDER BY source_revision DESC LIMIT 1""").scalar()
            members = {
                row["member_id"]: dict(row)
                for row in connection.exec_driver_sql(
                    "SELECT member_id, issuer, subject, email_key, role, status "
                    "FROM main.workspace_members WHERE operator_id=?",
                    (meta["operator_id"],),
                ).mappings()
            }
            pending_invites = {
                row["invite_id"]: dict(row)
                for row in connection.exec_driver_sql(
                    "SELECT invite_id, email_key, role, expires_at "
                    "FROM main.workspace_member_invites WHERE operator_id=? AND state='pending'",
                    (meta["operator_id"],),
                ).mappings()
            }
            return Check("hosted_access_store", "passed"), dict(
                meta,
                policy_receipt=receipt,
                members=members,
                pending_invites=pending_invites,
            )
    except HostedSchemaError, SchemaResourcesUnavailable:
        return Check("hosted_access_store", "failed", "incompatible_schema_or_records"), None
    except OSError, SQLAlchemyError, sqlite3.Error:
        return Check("hosted_access_store", "error", "unreadable_or_invalid"), None
    finally:
        engine.dispose()


def _check_subscription_row(sub: dict | None, access_meta: dict) -> Check:
    if sub is None:
        return Check("hosted_admin_store", "failed", "missing_workspace_subscription")
    if sub["workspace_id"] != access_meta["workspace_id"]:
        return Check("hosted_admin_store", "failed", "subscription_workspace_mismatch")
    if (
        sub["effective_policy_revision"] is not None
        and access_meta["policy_revision"] < sub["effective_policy_revision"]
    ):
        return Check("hosted_admin_store", "failed", "stale_access_policy_revision")
    if sub["dispatch_status"] in {"pending", "checking"}:
        return Check("hosted_admin_store", "skipped", "assignment_reconciliation_required")
    return _check_confirmed_assignment(sub, access_meta)


def _check_confirmed_assignment(sub: dict, access_meta: dict) -> Check:
    if (
        not access_meta.get("policy_receipt")
        or sub["effective_receipt_ref"] != "source-receipt:" + access_meta["policy_receipt"]
    ):
        return Check("hosted_admin_store", "failed", "policy_receipt_mismatch")
    if (
        sub["effective_policy_id"],
        sub["effective_plan_code"],
        sub["effective_policy_version"],
        sub["effective_max_units"],
        sub["effective_max_members"],
        sub["effective_storage_mode"],
        sub["effective_lifecycle"],
        sub["effective_starts_at"],
        sub["effective_expires_at"],
        sub["effective_policy_revision"],
    ) != (
        access_meta["effective_policy_id"],
        access_meta["plan_code"],
        access_meta["policy_version"],
        access_meta["max_units"],
        access_meta["max_members"],
        access_meta["storage_mode"],
        access_meta["subscription_lifecycle"],
        access_meta["subscription_effective_at"],
        access_meta["subscription_expires_at"],
        access_meta["policy_revision"],
    ):
        return Check("hosted_admin_store", "failed", "confirmed_subscription_mismatch")
    return Check("hosted_admin_store", "passed")


def _check_admin_member_routing(connection, access_meta: dict) -> Check | None:
    members = access_meta.get("members", {})
    pending_invites = access_meta.get("pending_invites", {})
    rows = (
        connection.exec_driver_sql(
            "SELECT invite_id, member_id, issuer, subject, email_key, role, status "
            "FROM main.workspace_member_routing "
            "WHERE operator_id=? AND status IN ('active','invited')",
            (access_meta["operator_id"],),
        )
        .mappings()
        .all()
    )
    active_routing_ids: set[str] = set()
    for row in rows:
        if row["status"] == "active":
            member = members.get(row["member_id"])
            if (
                member is None
                or member["status"] != "active"
                or member["issuer"] != row["issuer"]
                or member["subject"] != row["subject"]
                or member["role"] != row["role"]
                or member["email_key"] != row["email_key"]
            ):
                return Check("hosted_admin_store", "failed", "member_routing_mismatch")
            active_routing_ids.add(row["member_id"])
        else:
            invite = pending_invites.get(row["invite_id"])
            if (
                invite is None
                or invite["email_key"] != row["email_key"]
                or invite["role"] != row["role"]
            ):
                return Check("hosted_admin_store", "failed", "member_routing_mismatch")
    has_any_routing = (
        bool(rows)
        or connection.exec_driver_sql(
            "SELECT 1 FROM main.workspace_member_routing WHERE operator_id=? LIMIT 1",
            (access_meta["operator_id"],),
        ).first()
        is not None
    )
    if has_any_routing:
        expected_active_ids = {
            mid for mid, member in members.items() if member["status"] == "active"
        }
        if not expected_active_ids.issubset(active_routing_ids):
            return Check("hosted_admin_store", "failed", "member_routing_mismatch")
    return None


def _check_admin_assignment_rows(connection, access_meta: dict) -> Check:
    operator = (
        connection.exec_driver_sql(
            "SELECT operator_id, workspace_id, access_epoch, deployment_id "
            "FROM main.operators CROSS JOIN main.control_meta WHERE operator_id=?",
            (access_meta["operator_id"],),
        )
        .mappings()
        .one_or_none()
    )
    if operator is None or any(
        operator[key] != access_meta[key]
        for key in ("workspace_id", "access_epoch", "deployment_id")
    ):
        return Check("hosted_admin_store", "failed", "operator_assignment_mismatch")
    policy = (
        connection.exec_driver_sql(
            "SELECT policy_id, plan_code, policy_version, max_units, max_members, "
            "storage_mode, usable_bytes "
            "FROM main.workspace_policies WHERE policy_id=?",
            (access_meta["effective_policy_id"],),
        )
        .mappings()
        .one_or_none()
    )
    if policy is None or (
        policy["plan_code"],
        policy["policy_version"],
        policy["max_units"],
        policy["max_members"],
        policy["storage_mode"],
        policy["usable_bytes"],
    ) != (
        access_meta["plan_code"],
        access_meta["policy_version"],
        access_meta["max_units"],
        access_meta["max_members"],
        access_meta["storage_mode"],
        access_meta["usable_bytes"],
    ):
        return Check("hosted_admin_store", "failed", "effective_policy_mismatch")
    routing_failure = _check_admin_member_routing(connection, access_meta)
    if routing_failure is not None:
        return routing_failure
    sub = (
        connection.exec_driver_sql(
            "SELECT workspace_id, dispatch_status, effective_policy_id, effective_plan_code, "
            "effective_policy_version, effective_max_units, effective_max_members, "
            "effective_storage_mode, effective_lifecycle, effective_starts_at, "
            "effective_expires_at, effective_policy_revision, effective_receipt_ref "
            "FROM main.workspace_subscriptions WHERE operator_id=?",
            (access_meta["operator_id"],),
        )
        .mappings()
        .one_or_none()
    )
    return _check_subscription_row(dict(sub) if sub is not None else None, access_meta)


def _audit_hosted_admin_store(
    admin_db: Path,
    *,
    access_meta: dict,
    application_directory: Path,
) -> Check:
    try:
        snapshot = _snapshot_file(admin_db)
    except ValueError as exc:
        return Check("hosted_admin_store", "error", str(exc))
    engine = create_sqlite_engine(snapshot, snapshot=True)
    try:
        with engine.begin() as connection:
            validate_schema(
                connection,
                HostedStore.ADMIN,
                application_directory=application_directory,
            )
            return _check_admin_assignment_rows(connection, access_meta)
    except HostedSchemaError, SchemaResourcesUnavailable:
        return Check("hosted_admin_store", "failed", "incompatible_schema_or_records")
    except OSError, SQLAlchemyError, sqlite3.Error:
        return Check("hosted_admin_store", "error", "unreadable_or_invalid")
    finally:
        engine.dispose()


def _audit_exports_store(
    exports_db: Path,
    *,
    business_workspace_id: str,
    application_directory: Path,
) -> Check:
    try:
        snapshot = _snapshot_file(exports_db)
    except ValueError as exc:
        return Check("exports_store", "error", str(exc))
    engine = create_sqlite_engine(snapshot, snapshot=True)
    try:
        with engine.begin() as connection:
            validate_schema(
                connection,
                HostedStore.EXPORTS,
                application_directory=application_directory,
            )
            meta = (
                connection.exec_driver_sql("SELECT workspace_id FROM main.export_meta WHERE id=1")
                .mappings()
                .one_or_none()
            )
            if meta is not None and meta["workspace_id"] != business_workspace_id:
                return Check("exports_store", "failed", "workspace_id_mismatch")
            return Check("exports_store", "passed")
    except HostedSchemaError, SchemaResourcesUnavailable:
        return Check("exports_store", "failed", "incompatible_schema_or_records")
    except OSError, SQLAlchemyError, sqlite3.Error:
        return Check("exports_store", "error", "unreadable_or_invalid")
    finally:
        engine.dispose()


def _append_skipped_hosted_checks(
    checks: list[Check],
    reason: str,
    *,
    include_exports: bool,
) -> list[Check]:
    checks.append(Check("hosted_access_store", "skipped", reason))
    checks.append(Check("hosted_admin_store", "skipped", reason))
    if include_exports:
        checks.append(Check("exports_store", "skipped", reason))
    return checks


def audit_hosted_assignment(
    path: Path,
    *,
    access_db: Path | None = None,
    admin_db: Path | None = None,
    exports_db: Path | None = None,
    application_directory: Path | None = None,
) -> list[Check]:
    """Audit a business workspace plus optional hosted access/admin/exports snapshots read-only."""
    checks = audit(path)
    include_exports = exports_db is not None
    if not any(
        check.name == "schema_and_foreign_keys" and check.status == "passed" for check in checks
    ):
        return _append_skipped_hosted_checks(
            checks, "foundation_unverified", include_exports=include_exports
        )
    app_dir = application_directory or Path(__file__).resolve().parents[3]
    workspace_id = _read_business_workspace_id(path)
    if workspace_id is None:
        return _append_skipped_hosted_checks(
            checks, "invalid_metadata", include_exports=include_exports
        )

    access_meta: dict | None = None
    if access_db is None:
        checks.append(Check("hosted_access_store", "skipped", "store_unavailable"))
    else:
        access_check, access_meta = _audit_hosted_access_store(
            access_db,
            business_workspace_id=workspace_id,
            application_directory=app_dir,
        )
        if access_check.status == "passed" and access_meta is not None:
            profile_check = _check_business_member_profiles(path, access_meta)
            if profile_check is not None:
                access_check = profile_check
        checks.append(access_check)

    if admin_db is None:
        checks.append(Check("hosted_admin_store", "skipped", "store_unavailable"))
    elif access_meta is None:
        checks.append(Check("hosted_admin_store", "skipped", "access_store_unverified"))
    else:
        checks.append(
            _audit_hosted_admin_store(
                admin_db,
                access_meta=access_meta,
                application_directory=app_dir,
            )
        )
    if exports_db is not None:
        checks.append(
            _audit_exports_store(
                exports_db,
                business_workspace_id=workspace_id,
                application_directory=app_dir,
            )
        )
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Offline workspace directory or SQLite backup")
    parser.add_argument(
        "--access-db", type=Path, default=None, help="Optional hosted access SQLite snapshot"
    )
    parser.add_argument(
        "--admin-db", type=Path, default=None, help="Optional hosted Admin SQLite snapshot"
    )
    parser.add_argument(
        "--exports-db", type=Path, default=None, help="Optional DATA-004 exports SQLite snapshot"
    )
    parser.add_argument("--json", action="store_true", help="Print a JSON report")
    args = parser.parse_args(argv)
    try:
        if args.access_db is not None or args.admin_db is not None or args.exports_db is not None:
            checks = audit_hosted_assignment(
                args.snapshot,
                access_db=args.access_db,
                admin_db=args.admin_db,
                exports_db=args.exports_db,
            )
        else:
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
