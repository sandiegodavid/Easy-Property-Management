"""Privileged pre-evaluation collectors for hourly storage & combined budget alerts.

Runs as root (`ExecStartPre=+` in `epm-storage-alerts.service`) immediately before the
unprivileged `epm-blob-proxy` evaluator:
1. Measures per-operator deduplicated R2 evidence bytes by resolving each active operator's
   current business DB from `control/<id>/recovery.sqlite` (`recovery_meta.active_business_ref`),
   never assuming `live/` and never silently reporting 0 on unreadable databases.
2. Ingests measured gross cloud billing from a configured live billing producer command/feed
   combined with the freshly measured total R2 stored volume, or records an explicit unavailable
   snapshot when no live billing source is configured or reachable.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

from app.modules.hosted_admin.infrastructure.storage_alerts import (
    DEFAULT_MAX_INPUT_STALENESS_MS,
    DEFAULT_R2_FORWARD_USD_PER_GB,
    DEFAULT_WORKERS_PAID_USD,
    CombinedGrossSpendInput,
    _atomic_write_json,
    write_gross_billing_snapshot,
)

BYTES_PER_GB = Decimal("1000000000")


def _resolve_contained_incarnation(workspace_dir: Path, active_ref: str) -> Path:
    if workspace_dir.is_symlink():
        raise RuntimeError(f"Workspace directory cannot be a symlink: {workspace_dir}")
    ws_resolved = workspace_dir.resolve()
    rel = Path(active_ref)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise RuntimeError(f"Invalid active_business_ref: {active_ref!r}")
    cur = ws_resolved
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise RuntimeError(f"Symlink component in active_business_ref: {cur}")
    resolved = cur.resolve()
    if resolved == ws_resolved or ws_resolved not in resolved.parents:
        raise RuntimeError(f"active_business_ref escapes workspace_dir: {active_ref!r}")
    return resolved


def _resolve_active_business_db(workspace_dir: Path, control_dir: Path) -> Path:
    recovery_db = control_dir / "recovery.sqlite"
    if recovery_db.is_symlink() or not recovery_db.is_file():
        raise RuntimeError(f"Missing or invalid recovery metadata DB: {recovery_db}")
    with closing(sqlite3.connect(recovery_db.as_uri() + "?mode=ro", uri=True)) as conn:
        row = conn.execute("SELECT active_business_ref FROM recovery_meta WHERE id = 1").fetchone()
    if row is None or not row[0] or not str(row[0]).strip():
        raise RuntimeError(f"Missing active_business_ref in {recovery_db}")
    inc_dir = _resolve_contained_incarnation(workspace_dir, str(row[0]).strip())
    for candidate in (
        inc_dir / "database" / "property-management.sqlite",
        inc_dir / "property-management.sqlite",
    ):
        if candidate.is_symlink():
            raise RuntimeError(f"Active business DB cannot be a symlink: {candidate}")
        if candidate.is_file():
            return candidate
    raise RuntimeError(f"Active business DB not found under incarnation {inc_dir}")


def _measure_operator_r2_bytes(workspace_dir: Path, control_dir: Path) -> int:
    db_path = _resolve_active_business_db(workspace_dir, control_dir)
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(sz), 0) FROM ("
            "  SELECT fr.content_sha256, MAX(fr.size_bytes) AS sz "
            "  FROM file_records fr "
            "  JOIN file_content_locations fcl ON fcl.file_id = fr.id "
            "  WHERE fcl.storage_provider = 'r2' "
            "  GROUP BY fr.content_sha256"
            ")"
        ).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def _decode_tree_ref(data_root: Path, ref: str, expected_tree: str) -> Path:
    parts = str(ref).split(":", 1)
    if len(parts) != 2 or parts[0] != expected_tree or not parts[1] or "/" in parts[1]:
        raise RuntimeError(f"Invalid {expected_tree} binding ref: {ref!r}")
    return data_root / expected_tree / parts[1]


def collect_operator_r2_usage(
    *,
    inventory_db: Path,
    data_root: Path,
    output_path: Path,
    now_ms: int | None = None,
    owner: tuple[int, int] | None = None,
) -> dict[str, object]:
    """Measure per-operator deduplicated R2 bytes using recovery_meta.active_business_ref."""
    ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
    operators: dict[str, int] = {}
    errors: list[str] = []
    try:
        with closing(sqlite3.connect(inventory_db.as_uri() + "?mode=ro", uri=True)) as conn:
            rows = conn.execute(
                "SELECT rb.operator_id, rb.workspace_relative_ref, rb.access_relative_ref "
                "FROM resource_bindings rb "
                "JOIN operator_principals op ON op.operator_id = rb.operator_id "
                "WHERE op.retired_at IS NULL AND rb.role = 'active' AND rb.state != 'retired'"
            ).fetchall()
    except (OSError, sqlite3.Error) as exc:
        payload: dict[str, object] = {
            "collected_at_ms": ts,
            "complete": False,
            "errors": [f"inventory_unreadable:{type(exc).__name__}"],
            "operators": {},
        }
        _atomic_write_json(output_path, payload, owner=owner)
        return payload

    for op_id, ws_ref, ctrl_ref in rows:
        try:
            ws_dir = _decode_tree_ref(data_root, ws_ref, "workspace")
            ctrl_dir = _decode_tree_ref(data_root, ctrl_ref, "control")
            operators[str(op_id)] = _measure_operator_r2_bytes(ws_dir, ctrl_dir)
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            errors.append(f"{op_id}:{exc}")

    payload = {
        "collected_at_ms": ts,
        "complete": len(errors) == 0,
        "errors": errors,
        "operators": operators,
    }
    _atomic_write_json(output_path, payload, owner=owner)
    return payload


def _validate_source_timestamp(
    data: dict[str, object],
    *,
    now_ms: int,
    max_staleness_ms: int,
    require_timestamp: bool,
) -> tuple[int | None, str | None]:
    if "collected_at_ms" not in data:
        if require_timestamp:
            return None, "stale"
        return now_ms, None
    collected = data.get("collected_at_ms")
    if (
        not isinstance(collected, int)
        or isinstance(collected, bool)
        or not (0 <= (now_ms - collected) <= max_staleness_ms)
    ):
        return None, "stale"
    return collected, None


def _read_billing_command(
    command: list[str], *, now_ms: int | None, max_staleness_ms: int
) -> tuple[dict[str, object] | None, str | None]:
    try:
        # Capture raw bytes so invalid UTF-8 on stdout/stderr never aborts ExecStartPre.
        res = subprocess.run(command, capture_output=True, check=False, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"billing_command:{type(exc).__name__}"
    # Read wall clock AFTER command returns so start < measurement <= completion is valid.
    validation_now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if res.returncode != 0:
        return None, f"billing_command:exit_{res.returncode}"
    try:
        data = json.loads(res.stdout.decode("utf-8"))
    except UnicodeDecodeError, ValueError:
        return None, "billing_command:invalid_json"
    if not isinstance(data, dict):
        return None, "billing_command:invalid_json"
    source_ts, ts_err = _validate_source_timestamp(
        data, now_ms=validation_now_ms, max_staleness_ms=max_staleness_ms, require_timestamp=False
    )
    if ts_err is not None or source_ts is None:
        return None, f"billing_command:{ts_err}"
    return {**data, "collected_at_ms": source_ts}, None


def _read_billing_feed(
    feed_path: Path, *, now_ms: int | None, max_staleness_ms: int
) -> tuple[dict[str, object] | None, str | None]:
    if not feed_path.is_file():
        return None, "billing_feed:missing"
    try:
        data = json.loads(feed_path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None, "billing_feed:invalid"
    if not isinstance(data, dict):
        return None, "billing_feed:invalid"
    validation_now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    source_ts, ts_err = _validate_source_timestamp(
        data, now_ms=validation_now_ms, max_staleness_ms=max_staleness_ms, require_timestamp=True
    )
    if ts_err is not None or source_ts is None:
        return None, f"billing_feed:{ts_err}"
    return {**data, "collected_at_ms": source_ts}, None


def _read_billing_source(
    billing_config_path: Path, *, now_ms: int | None, max_staleness_ms: int
) -> tuple[dict[str, object] | None, str | None]:
    if not billing_config_path.is_file():
        return None, "billing_config:missing"
    try:
        cfg = json.loads(billing_config_path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None, "billing_config:invalid"
    if not isinstance(cfg, dict):
        return None, "billing_config:invalid"

    command = cfg.get("command")
    if isinstance(command, list) and command and all(isinstance(c, str) for c in command):
        return _read_billing_command(command, now_ms=now_ms, max_staleness_ms=max_staleness_ms)

    feed_path_raw = cfg.get("feed_path")
    if isinstance(feed_path_raw, str) and feed_path_raw:
        return _read_billing_feed(
            Path(feed_path_raw), now_ms=now_ms, max_staleness_ms=max_staleness_ms
        )

    return None, "billing_config:no_producer"


def _parse_finite_usd(value: object, *, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field}:missing")
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field}:non_finite_or_negative")
    return amount


def _build_spend_from_source(
    source_data: dict[str, object], *, measured_r2_gb: Decimal
) -> CombinedGrossSpendInput:
    if "gcp_gross_usd" not in source_data:
        raise ValueError("gcp_gross_usd:missing")
    explicit_r2_raw = source_data.get("explicit_r2_storage_usd")
    explicit_r2 = (
        _parse_finite_usd(explicit_r2_raw, field="explicit_r2_storage_usd")
        if explicit_r2_raw is not None
        else None
    )
    return CombinedGrossSpendInput(
        gcp_gross_usd=_parse_finite_usd(source_data["gcp_gross_usd"], field="gcp_gross_usd"),
        cloudflare_workers_usd=_parse_finite_usd(
            source_data.get("cloudflare_workers_usd", DEFAULT_WORKERS_PAID_USD),
            field="cloudflare_workers_usd",
        ),
        r2_total_stored_gb=measured_r2_gb,
        r2_unit_price_usd=_parse_finite_usd(
            source_data.get("r2_unit_price_usd", DEFAULT_R2_FORWARD_USD_PER_GB),
            field="r2_unit_price_usd",
        ),
        r2_ops_overage_usd=_parse_finite_usd(
            source_data.get("r2_ops_overage_usd", "0.00"),
            field="r2_ops_overage_usd",
        ),
        explicit_r2_storage_usd=explicit_r2,
    )


def collect_gross_billing(
    *,
    operator_usage: dict[str, object],
    billing_config_path: Path,
    output_path: Path,
    now_ms: int | None = None,
    owner: tuple[int, int] | None = None,
) -> dict[str, object]:
    """Ingest live gross billing combined with measured R2 stored GB, or mark unavailable."""
    source_data, err = _read_billing_source(
        billing_config_path, now_ms=now_ms, max_staleness_ms=DEFAULT_MAX_INPUT_STALENESS_MS
    )
    ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if err is not None or source_data is None:
        payload: dict[str, object] = {"collected_at_ms": ts, "complete": False, "error": err}
        _atomic_write_json(output_path, payload, owner=owner)
        return payload

    ops = operator_usage.get("operators") if isinstance(operator_usage, dict) else None
    total_r2_bytes = sum(int(v) for v in ops.values()) if isinstance(ops, dict) else 0
    measured_r2_gb = Decimal(total_r2_bytes) / BYTES_PER_GB
    try:
        spend = _build_spend_from_source(source_data, measured_r2_gb=measured_r2_gb)
    except (InvalidOperation, KeyError, TypeError, ValueError) as exc:
        payload = {
            "collected_at_ms": ts,
            "complete": False,
            "error": f"billing_source:{exc}",
        }
        _atomic_write_json(output_path, payload, owner=owner)
        return payload
    source_collected_at_ms = source_data.get("collected_at_ms")
    effective_ts = (
        source_collected_at_ms
        if isinstance(source_collected_at_ms, int) and not isinstance(source_collected_at_ms, bool)
        else ts
    )
    return write_gross_billing_snapshot(
        output_path,
        spend=spend,
        collected_at_ms=effective_ts,
        source=str(source_data.get("source", "measured-billing-collector")),
        owner=owner,
    )


def build_collectors_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Privileged pre-evaluation collector for operator R2 usage and gross billing."
    )
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--metrics-dir", type=Path, required=True)
    parser.add_argument(
        "--billing-config", type=Path, default=Path("/etc/epm/billing-collector.json")
    )
    parser.add_argument("--owner-uid", type=int, default=None)
    parser.add_argument("--owner-gid", type=int, default=None)
    parser.add_argument("--now-ms", type=int, default=None)
    return parser


def run_collectors_cli(argv: list[str] | None = None) -> int:
    args = build_collectors_cli_parser().parse_args(argv)
    owner = (
        (args.owner_uid, args.owner_gid)
        if args.owner_uid is not None and args.owner_gid is not None and os.geteuid() == 0
        else None
    )
    usage = collect_operator_r2_usage(
        inventory_db=args.inventory,
        data_root=args.data_root,
        output_path=args.metrics_dir / "operator-r2-usage.json",
        now_ms=args.now_ms,
        owner=owner,
    )
    billing = collect_gross_billing(
        operator_usage=usage,
        billing_config_path=args.billing_config,
        output_path=args.metrics_dir / "gross-billing.json",
        now_ms=args.now_ms,
        owner=owner,
    )
    print(
        json.dumps(
            {
                "usage_complete": bool(usage.get("complete", False)),
                "billing_complete": bool(billing.get("complete", True)),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(run_collectors_cli())
