"""Tests for the read-only workspace diagnostic CLI and brownfield validation."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from app.bootstrap.operator_inventory_commands import inventory_fingerprint
from app.modules.workspace.application.service import LocalConfig, WorkspaceService
from app.platform.diagnose_workspace import diagnose_database, main


def _create_workspace(tmp_path: Path) -> Path:
    config = tmp_path / "workspace-config.json"
    ws = WorkspaceService(LocalConfig(config, tmp_path / "workspace"))
    ws.initialize()
    return ws.paths.database


def test_diagnose_workspace_passes_on_clean_database(tmp_path: Path, capsys) -> None:
    db_path = _create_workspace(tmp_path)
    report = diagnose_database(db_path)
    assert report["status"] == "ok", report
    assert main([str(db_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"


def test_diagnose_workspace_accepts_brownfield_legacy_postal_recovery(tmp_path: Path) -> None:
    db_path = _create_workspace(tmp_path)
    legacy_payload = {
        "displayName": "Legacy Brownfield Property",
        "addressLine1": "100 Main St",
        "city": "Portland",
        "region": "OR",
        "postalCode": "ABCDE",
        "countryCode": "US",
        "propertyType": "single_family_home",
        "ownerships": [{"ownerKind": "local_operator", "shareBasisPoints": 10000}],
        "expectedPropertyRevision": 0,
    }
    digest = inventory_fingerprint("create_property", None, legacy_payload, str(uuid4()))
    assert isinstance(digest, str) and digest

    report = diagnose_database(db_path)
    assert report["status"] == "ok", report


def test_diagnose_workspace_pinpoints_corrupted_alembic_version_without_mutating(
    tmp_path: Path, capsys
) -> None:
    db_path = _create_workspace(tmp_path)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE alembic_version SET version_num = '0000_stale'")
        conn.commit()
    finally:
        conn.close()
    before_bytes = db_path.read_bytes()

    exit_code = main([str(db_path), "--json"])
    assert exit_code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "invalid"
    assert any(item["validator"] == "alembic_version" for item in payload["findings"])
    assert db_path.read_bytes() == before_bytes
