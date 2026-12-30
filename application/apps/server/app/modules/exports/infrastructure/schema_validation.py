"""Shared read-only record validator for exports.sqlite (HostedStore.EXPORTS)."""

from __future__ import annotations

import json

from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    ExportStoreError,
    assert_safe_metadata_mapping,
)
from app.modules.exports.domain.models import DisclosureFlag

_ALLOWED_DISCLOSURE_KEYS: frozenset[str] = frozenset(flag.value for flag in DisclosureFlag)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field in exports store.")
        result[key] = value
    return result


def _parse_json_object(raw: str) -> dict[str, object]:
    parsed = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object in exports store.")
    return parsed


def _validate_disclosures_json(raw: str | None) -> None:
    if raw is None:
        return
    obj = _parse_json_object(raw)
    if set(obj) - _ALLOWED_DISCLOSURE_KEYS:
        raise ValueError("Unexpected disclosure flag in exports store.")
    if any(not isinstance(val, bool) for val in obj.values()):
        raise ValueError("Disclosure flag must be boolean.")


def _validate_reusable_selection_json(raw: str | None) -> None:
    if raw is None:
        return
    obj = _parse_json_object(raw)
    if set(obj) != {"datasets"}:
        raise ValueError("reusable_selection_json must contain only non-sensitive datasets.")
    datasets = obj["datasets"]
    if not isinstance(datasets, list) or any(not isinstance(item, str) for item in datasets):
        raise ValueError("reusable_selection_json.datasets must be a list of strings.")


def _validate_safe_json(raw: str | None, *, label: str) -> None:
    if raw is None:
        return
    obj = _parse_json_object(raw)
    try:
        assert_safe_metadata_mapping(obj, label=label)
    except ExportStoreError as exc:
        raise ValueError(exc.message) from exc


def _validate_operations_and_transients(connection) -> None:
    transients = {
        row["operation_id"]: dict(row)
        for row in connection.exec_driver_sql(
            "SELECT operation_id, artifact_handle, expires_at FROM main.export_transient_results"
        ).mappings()
    }
    meta = (
        connection.exec_driver_sql(
            "SELECT workspace_id, workspace_generation FROM main.export_meta WHERE id=1"
        )
        .mappings()
        .one_or_none()
    )
    seen_transients: set[str] = set()
    for row in connection.exec_driver_sql(
        "SELECT operation_id, workspace_id, workspace_generation, artifact_state, "
        "artifact_handle, expires_at, reusable_selection_json, disclosures_json "
        "FROM main.export_operations"
    ).mappings():
        if meta is not None and row["workspace_id"] != meta["workspace_id"]:
            raise ValueError("Export operation workspace_id mismatches export_meta.")
        if meta is not None and row["workspace_generation"] > meta["workspace_generation"]:
            raise ValueError("Export operation generation exceeds export_meta.")
        _validate_reusable_selection_json(row["reusable_selection_json"])
        _validate_disclosures_json(row["disclosures_json"])
        transient = transients.get(row["operation_id"])
        if row["artifact_state"] == ArtifactState.AVAILABLE.value:
            if transient is None:
                raise ValueError("Available export artifact missing transient result row.")
            if (
                transient["artifact_handle"] != row["artifact_handle"]
                or transient["expires_at"] != row["expires_at"]
            ):
                raise ValueError("Transient result mismatches operation handle or expiry.")
            seen_transients.add(row["operation_id"])
        elif transient is not None:
            raise ValueError("Non-available export operation retains transient result row.")
    if seen_transients != set(transients):
        raise ValueError("Orphan transient result row without available export operation.")


def _validate_datasets_and_events(connection) -> None:
    for row in connection.exec_driver_sql(
        "SELECT disclosure_flags_json FROM main.export_datasets"
    ).mappings():
        _validate_disclosures_json(row["disclosure_flags_json"])

    last_seq_by_ws: dict[str, int] = {}
    for row in connection.exec_driver_sql(
        "SELECT workspace_id, sequence_no, measurements_json "
        "FROM main.export_events ORDER BY workspace_id, sequence_no"
    ).mappings():
        _validate_safe_json(row["measurements_json"], label="export_events.measurements_json")
        ws_id = row["workspace_id"]
        seq = row["sequence_no"]
        prev = last_seq_by_ws.get(ws_id, 0)
        if seq <= prev:
            raise ValueError("Non-monotonic export_events sequence.")
        last_seq_by_ws[ws_id] = seq


def validate_exports_records(connection) -> None:
    """Validate retained exports.sqlite rows read-only inside caller's snapshot."""
    _validate_operations_and_transients(connection)
    _validate_datasets_and_events(connection)
