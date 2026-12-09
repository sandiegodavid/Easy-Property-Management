"""Slice 1 tests: Tier 1 (DDL-only) vs Tier 2 (per-module) validation, runtime & local backup."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import pytest

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.workspace.application.backup_service import BackupService
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.modules.workspace.application.service import LocalConfig, WorkspaceError, WorkspaceService
from app.platform.product_migrations import (
    ProductSchemaError,
    validate_latest_schema,
    validate_tiered_schema,
)


def _init_workspace(tmp_path: Path) -> tuple[WorkspaceService, Path]:
    config_path = tmp_path / "workspace-config.json"
    workspace_dir = tmp_path / "workspace"
    config_path.write_text(json.dumps({"localWorkspacePath": str(workspace_dir)}), encoding="utf-8")
    ws = WorkspaceService(LocalConfig(config_path, workspace_dir))
    ws.initialize()
    return ws, ws.paths.database


def test_tier1_ddl_failure_in_intake_blocks_entire_workspace(tmp_path: Path) -> None:
    ws, db_path = _init_workspace(tmp_path)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("DROP TRIGGER intake_source_operations_no_update")
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(ProductSchemaError):
        validate_tiered_schema(db_path)

    runtime = WorkspaceRuntime(ws)
    runtime.start()
    try:
        assert not runtime.ready
        assert runtime.reason_code == "workspace_invalid"
    finally:
        runtime.stop()


def test_tier2_isolation_respects_blocked_vs_read_only_access_modes(
    tmp_path: Path, monkeypatch
) -> None:
    ws, db_path = _init_workspace(tmp_path)
    monkeypatch.setattr(
        "app.platform.product_migrations.validate_finance_data",
        lambda _conn: (_ for _ in ()).throw(ValueError("FIN-007 conflict")),
    )
    monkeypatch.setattr(
        "app.platform.product_migrations.validate_vendor_all_data",
        lambda _conn: (_ for _ in ()).throw(ValueError("VEND-001 audit drift")),
    )

    with pytest.raises(ProductSchemaError):
        validate_latest_schema(db_path)

    runtime = WorkspaceRuntime(ws)
    runtime.start()
    try:
        assert runtime.ready
        assert set(runtime.degraded_modules) == {"finance", "vendors"}
        assert runtime.degraded_modules["finance"].access_mode == "blocked"
        assert runtime.degraded_modules["vendors"].access_mode == "read_only"

        assert runtime.is_module_blocked("finance", write=False)
        assert runtime.is_module_blocked("finance", write=True)
        assert runtime.is_module_read_blocked("finance")

        assert not runtime.is_module_blocked("vendors", write=False)
        assert runtime.is_module_blocked("vendors", write=True)
        assert not runtime.is_module_read_blocked("vendors")

        assert not runtime.is_module_blocked("portfolio", write=False)
        assert not runtime.is_module_blocked("portfolio", write=True)

        notices = runtime.degraded_operator_notices()
        assert [item["module"] for item in notices] == ["finance", "vendors"]
        assert notices[0]["accessMode"] == "blocked"
        assert notices[1]["accessMode"] == "read_only"

        epoch_before = runtime.read_epoch
        monkeypatch.setattr(
            "app.platform.product_migrations.validate_finance_data",
            lambda _conn: None,
        )
        changed = runtime.recheck_degraded_modules(modules={"finance"})
        assert changed is True
        assert runtime.read_epoch != epoch_before
        assert set(runtime.degraded_modules) == {"vendors"}
    finally:
        runtime.stop()


def test_local_backup_and_restore_support_allow_degraded_capture(
    tmp_path: Path, monkeypatch
) -> None:
    ws, _db_path = _init_workspace(tmp_path)
    monkeypatch.setattr(
        "app.platform.product_migrations.validate_finance_data",
        lambda _conn: (_ for _ in ()).throw(ValueError("FIN-007 conflict")),
    )
    recorder = AuditRecorder(SQLiteAuditRepository(ws.paths.database))
    backups = BackupService(
        ws,
        recorder,
        lambda db: AuditRecorder(SQLiteAuditRepository(db)),
    )
    passphrase = "CorrectHorseBatteryStaple!2026"
    strict_dest = tmp_path / "strict.epmbackup"
    with pytest.raises(WorkspaceError):
        backups.create_backup(passphrase, output_path=strict_dest)

    degraded_dest = tmp_path / "pre-fix.epmbackup"
    result = backups.create_backup(
        passphrase,
        output_path=degraded_dest,
        allow_degraded_capture=True,
    )
    assert result.archive_path.is_file()
    assert result.degraded_modules == ("finance",)

    restored_dir = tmp_path / "restored-workspace"
    restored = backups.restore(result.archive_path, passphrase, restored_dir, allow_degraded=True)
    assert restored.workspace_path == restored_dir.resolve()
    assert restored.degraded_modules == ("finance",)
