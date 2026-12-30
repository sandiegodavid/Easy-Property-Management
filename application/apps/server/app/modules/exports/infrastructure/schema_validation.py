"""Shared read-only record validator for exports.sqlite (HostedStore.EXPORTS)."""

from __future__ import annotations

from collections.abc import Mapping
import json

from app.modules.exports.domain.contract_v1 import DATASETS_V1
from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    ExportStoreError,
    assert_safe_metadata_mapping,
)
from app.modules.exports.domain.models import DisclosureFlag

_ALLOWED_DISCLOSURE_KEYS: frozenset[str] = frozenset(flag.value for flag in DisclosureFlag)
_SELECTABLE_NON_OPT_IN_KEYS: frozenset[str] = frozenset(
    item.key for item in DATASETS_V1 if item.selectable and item.required_disclosure is None
)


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
    if not isinstance(datasets, list) or not datasets:
        raise ValueError("reusable_selection_json.datasets must be a non-empty list.")
    if any(not isinstance(item, str) for item in datasets):
        raise ValueError("reusable_selection_json.datasets must contain strings.")
    if len(set(datasets)) != len(datasets):
        raise ValueError("reusable_selection_json.datasets contains duplicates.")
    if any(item not in _SELECTABLE_NON_OPT_IN_KEYS for item in datasets):
        raise ValueError("reusable_selection_json.datasets contains invalid or opt-in dataset.")


def _validate_safe_json(raw: str | None, *, label: str) -> None:
    if raw is None:
        return
    obj = _parse_json_object(raw)
    try:
        assert_safe_metadata_mapping(obj, label=label)
    except ExportStoreError as exc:
        raise ValueError(exc.message) from exc


def _validate_operation_dataset_coherence(
    op: Mapping[str, object],
    stats: Mapping[str, int],
) -> None:
    state = str(op["lifecycle_state"])
    if state in {"complete", "partial"}:
        if stats["pending"] != 0:
            raise ValueError("Deliverable export operation retains pending dataset rows.")
        if stats["selected_included"] < 1:
            raise ValueError("Deliverable export operation has zero included selected datasets.")
        has_incomplete = stats["failed"] > 0 or stats["selected_skipped"] > 0
        if (state == "partial") != has_incomplete:
            raise ValueError("Deliverable export lifecycle_state disagrees with dataset outcomes.")
    if state in {"complete", "partial", "failed"}:
        if (
            int(op["included_dataset_count"]) != stats["included"]
            or int(op["failed_dataset_count"]) != stats["failed"]
            or int(op["skipped_dataset_count"]) != stats["skipped"]
            or int(op["warning_count"]) != stats["warnings"]
        ):
            raise ValueError("Export operation summary counts mismatch export_datasets.")


def _load_dataset_stats_by_operation(connection) -> dict[str, dict[str, int]]:
    stats_by_op: dict[str, dict[str, int]] = {}
    for row in connection.exec_driver_sql(
        "SELECT operation_id, selection_origin, disclosure_flags_json, outcome_status, warning_count "
        "FROM main.export_datasets"
    ).mappings():
        _validate_disclosures_json(row["disclosure_flags_json"])
        op_id = str(row["operation_id"])
        bucket = stats_by_op.setdefault(
            op_id,
            {
                "pending": 0,
                "included": 0,
                "failed": 0,
                "skipped": 0,
                "warnings": 0,
                "selected_included": 0,
                "selected_skipped": 0,
            },
        )
        status = str(row["outcome_status"])
        origin = str(row["selection_origin"])
        if status in {"pending", "included", "failed", "skipped"}:
            bucket[status] += 1
        if origin == "selected" and status == "included":
            bucket["selected_included"] += 1
        if origin == "selected" and status == "skipped":
            bucket["selected_skipped"] += 1
        bucket["warnings"] += int(row["warning_count"])
    return stats_by_op


def _validate_operations_and_transients(
    connection,
    meta: Mapping[str, object] | None,
    stats_by_op: Mapping[str, Mapping[str, int]],
) -> None:
    transients = {
        row["operation_id"]: dict(row)
        for row in connection.exec_driver_sql(
            "SELECT operation_id, artifact_handle, expires_at FROM main.export_transient_results"
        ).mappings()
    }
    seen_transients: set[str] = set()
    for row in connection.exec_driver_sql(
        "SELECT operation_id, workspace_id, workspace_generation, lifecycle_state, "
        "artifact_state, artifact_handle, expires_at, included_dataset_count, "
        "failed_dataset_count, skipped_dataset_count, warning_count, "
        "reusable_selection_json, disclosures_json "
        "FROM main.export_operations"
    ).mappings():
        if meta is None:
            raise ValueError("Unbound export_meta with existing export_operations.")
        if row["workspace_id"] != meta["workspace_id"]:
            raise ValueError("Export operation workspace_id mismatches export_meta.")
        if row["workspace_generation"] > meta["workspace_generation"]:
            raise ValueError("Export operation generation exceeds export_meta.")
        _validate_reusable_selection_json(row["reusable_selection_json"])
        _validate_disclosures_json(row["disclosures_json"])
        empty_stats = {
            "pending": 0,
            "included": 0,
            "failed": 0,
            "skipped": 0,
            "warnings": 0,
            "selected_included": 0,
            "selected_skipped": 0,
        }
        _validate_operation_dataset_coherence(
            row, stats_by_op.get(str(row["operation_id"]), empty_stats)
        )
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


def _validate_events(connection, meta: Mapping[str, object] | None) -> None:
    last_seq_by_ws: dict[str, int] = {}
    for row in connection.exec_driver_sql(
        "SELECT workspace_id, workspace_generation, sequence_no, measurements_json "
        "FROM main.export_events ORDER BY workspace_id, sequence_no"
    ).mappings():
        if meta is None:
            raise ValueError("Unbound export_meta with existing export_events.")
        if row["workspace_id"] != meta["workspace_id"]:
            raise ValueError("Export event workspace_id mismatches export_meta.")
        if row["workspace_generation"] > meta["workspace_generation"]:
            raise ValueError("Export event generation exceeds export_meta.")
        _validate_safe_json(row["measurements_json"], label="export_events.measurements_json")
        ws_id = str(row["workspace_id"])
        seq = int(row["sequence_no"])
        prev = last_seq_by_ws.get(ws_id, 0)
        if seq <= prev:
            raise ValueError("Non-monotonic export_events sequence.")
        last_seq_by_ws[ws_id] = seq


def validate_exports_records(connection) -> None:
    """Validate retained exports.sqlite rows read-only inside caller's snapshot."""
    meta = (
        connection.exec_driver_sql(
            "SELECT workspace_id, workspace_generation FROM main.export_meta WHERE id=1"
        )
        .mappings()
        .one_or_none()
    )
    stats_by_op = _load_dataset_stats_by_operation(connection)
    _validate_operations_and_transients(connection, meta, stats_by_op)
    _validate_events(connection, meta)
