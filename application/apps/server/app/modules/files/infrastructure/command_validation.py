"""Exact-schema and retained immutable Files command history."""

from __future__ import annotations

from dataclasses import replace
import json
import re

from sqlalchemy import CheckConstraint, inspect, select, text

from app.modules.files.application.command_specs import FILE_COMMAND_SPECS, FILE_RECEIPT_ADAPTER
from app.modules.files.application.errors import FileError, normalize_filename, normalize_media_type
from app.modules.files.infrastructure.command_triggers import FILE_COMMAND_TRIGGERS
from app.modules.files.infrastructure.sqlalchemy_models import (
    FileCommandOperationModel,
    FileLinkModel,
    FileRecordModel,
)
from app.platform.command_history import (
    ChainValidatorConfig,
    ProofContext,
    canonical_uuid,
    validate_command_chain,
)
from app.platform.migration_errors import MigrationSchemaError


class _FileReceiptStorage:
    def load_ordered_receipts(self, connection):
        return connection.execute(
            select(FileCommandOperationModel.__table__).order_by(text("rowid"))
        ).mappings()


def _sql(value):
    return " ".join(str(value).replace('"', "").split()).casefold()


def validate_file_commands(connection):
    table = FileCommandOperationModel.__table__
    inspector = inspect(connection)
    columns = inspector.get_columns(table.name)
    if {
        (c["name"], str(c["type"]).upper(), c["nullable"], bool(c["primary_key"])) for c in columns
    } != {(c.name, str(c.type).upper(), c.nullable, c.primary_key) for c in table.columns}:
        raise MigrationSchemaError("Files command columns are incompatible.")
    if any(c["default"] is not None for c in columns):
        raise MigrationSchemaError("Files command defaults are incompatible.")
    if {
        (tuple(c["constrained_columns"]), c["referred_table"], tuple(c["referred_columns"]))
        for c in inspector.get_foreign_keys(table.name)
    } != {
        ((fk.parent.name,), fk.column.table.name, (fk.column.name,)) for fk in table.foreign_keys
    }:
        raise MigrationSchemaError("Files command foreign keys are incompatible.")
    if {
        (c["name"], tuple(c["column_names"]), bool(c["unique"]))
        for c in inspector.get_indexes(table.name)
    } != {
        (i.name, tuple(c.name for c in i.columns), bool(i.unique)) for i in table.indexes
    } or inspector.get_unique_constraints(table.name):
        raise MigrationSchemaError("Files command indexes are incompatible.")
    if any(
        c.get("dialect_options", {}).get("sqlite_where") is not None
        for c in inspector.get_indexes(table.name)
    ):
        raise MigrationSchemaError("Files command key uniqueness must be unconditional.")
    if {_sql(c["sqltext"]) for c in inspector.get_check_constraints(table.name)} != {
        _sql(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
    }:
        raise MigrationSchemaError("Files command checks are incompatible.")
    actual_triggers = dict(
        connection.execute(
            text(
                "SELECT name,sql FROM sqlite_master WHERE type='trigger' "
                "AND name NOT LIKE 'epm_closed_%' AND tbl_name='file_command_operations'"
            )
        ).all()
    )
    if {k: _sql(v) for k, v in actual_triggers.items()} != {
        k: _sql(v) for k, v in FILE_COMMAND_TRIGGERS.items()
    }:
        raise MigrationSchemaError("Files command append-only triggers are incompatible.")

    links = {
        row["id"]: dict(row)
        for row in connection.execute(select(FileLinkModel.__table__)).mappings()
    }
    records = {
        row["id"]: dict(row)
        for row in connection.execute(select(FileRecordModel.__table__)).mappings()
    }

    def prove(ctx: ProofContext) -> None:
        _prove_file_command(ctx, links, records)

    specs = {action: replace(spec, proof=prove) for action, spec in FILE_COMMAND_SPECS.items()}
    config = ChainValidatorConfig(
        specs=specs,
        adapter=FILE_RECEIPT_ADAPTER,
        request_validator=_validate_file_request,
        check_current_states=False,
    )
    try:
        validate_command_chain(connection, config=config, storage=_FileReceiptStorage())
    except (ValueError, TypeError, KeyError, FileError) as error:
        raise MigrationSchemaError(f"A retained Files command is invalid: {error}") from error


def _validate_file_request(row, _request, result) -> None:
    canonical_uuid(row["file_id"])
    if not re.fullmatch(r"[0-9a-f]{64}", str(row["request_fingerprint"])):
        raise ValueError("Invalid fingerprint")
    if not str(row["created_at"]).endswith(("+00:00", "Z")):
        raise ValueError("Command timestamp must be UTC")
    if result.get("operationId") != row["id"]:
        raise ValueError("Rewritten command identity")


def _prove_file_command(ctx: ProofContext, links: dict, records: dict) -> None:
    row, request, result = ctx.row, ctx.request, ctx.response
    link = links[row["link_id"]]
    record = records[row["file_id"]]
    if link["file_id"] != record["id"]:
        raise ValueError("Command association mismatch")
    if row["action"] == "upload":
        _prove_upload(request, result, record, link, ctx.correlated_events)
    else:
        _prove_archive(row, request, result, link, ctx.correlated_events)


def _prove_upload(request, result, record, link, events) -> None:
    if set(request) != {
        "originalName",
        "mediaType",
        "contentSha256",
        "entityType",
        "entityId",
        "purpose",
    }:
        raise ValueError("Invalid upload command")
    if (
        normalize_filename(request["originalName"]) != request["originalName"]
        or normalize_media_type(request["mediaType"]) != request["mediaType"]
    ):
        raise ValueError("Invalid normalized metadata")
    expected = {
        "id": record["id"],
        "originalName": record["original_name"],
        "mediaType": record["media_type"],
        "contentSha256": record["content_sha256"],
        "sizeBytes": record["size_bytes"],
        "createdAt": record["created_at"],
    }
    if (
        type(result["sizeBytes"]) is not int
        or any(result.get(k) != v for k, v in expected.items())
        or any(request[k] != expected[k] for k in ("originalName", "mediaType", "contentSha256"))
    ):
        raise ValueError("Rewritten upload result")
    if (
        result["storageState"] != "available"
        or result["verifiedAt"] != record["created_at"]
        or result["storageProvider"] not in {"local", "r2"}
        or result.get("integrityCheckState") != "verified"
    ):
        raise ValueError("Invalid original publication state")
    if set(result) != set(expected) | {
        "storageProvider",
        "storageState",
        "integrityCheckState",
        "verifiedAt",
        "links",
        "operationId",
    }:
        raise ValueError("Unexpected upload result fields")
    expected_link = _link_result(link, archived=False)
    if (
        not isinstance(result["links"], list)
        or len(result["links"]) != 1
        or type(result["links"][0].get("revision")) is not int
        or result["links"] != [expected_link]
        or any(request[k] != expected_link[k] for k in ("entityType", "entityId", "purpose"))
    ):
        raise ValueError("Rewritten upload link")
    _check_event(events, "file", record["id"], expected, before=None)
    _check_event(
        events,
        "file_link",
        link["id"],
        {k: v for k, v in expected_link.items() if k not in {"id", "revision"}},
        before=None,
    )


def _prove_archive(row, request, result, link, events) -> None:
    if (
        set(request) != {"linkId", "expectedRevision", "confirmed", "reason"}
        or request["expectedRevision"] != 1
        or type(request["expectedRevision"]) is not int
        or request["confirmed"] is not True
        or request["linkId"] != link["id"]
    ):
        raise ValueError("Invalid archive command")
    expected_link = _link_result(link, archived=True)
    if (
        link["archived_at"] is None
        or type(result["revision"]) is not int
        or request["reason"] != link["archive_reason"]
        or result != expected_link | {"updatedAt": link["archived_at"], "operationId": row["id"]}
    ):
        raise ValueError("Rewritten archive result")
    _check_event(
        events,
        "file_link",
        link["id"],
        {k: v for k, v in expected_link.items() if k not in {"id", "revision"}},
        before={
            k: v
            for k, v in _link_result(link, archived=False).items()
            if k not in {"id", "revision"}
        },
    )


def _check_event(events, entity_type: str, entity_id: str, expected: dict, *, before) -> None:
    matching = [
        ev for ev in events if ev["entity_type"] == entity_type and ev["entity_id"] == entity_id
    ]
    if len(matching) != 1:
        raise ValueError("Missing correlated command audit")
    after = json.loads(matching[0]["after_snapshot"])
    actual_before = (
        json.loads(matching[0]["before_snapshot"]) if matching[0]["before_snapshot"] else None
    )
    if actual_before != before:
        raise ValueError("Invalid command audit before-state or actor")
    if any(after.get(k) != v for k, v in expected.items()):
        raise ValueError("Rewritten command audit")


def _link_result(link, *, archived):
    return {
        "id": link["id"],
        "fileId": link["file_id"],
        "entityType": link["entity_type"],
        "entityId": link["entity_id"],
        "purpose": link["purpose"],
        "createdAt": link["created_at"],
        "archivedAt": link["archived_at"] if archived else None,
        "archiveReason": link["archive_reason"] if archived else None,
        "revision": 2 if archived else 1,
    }
