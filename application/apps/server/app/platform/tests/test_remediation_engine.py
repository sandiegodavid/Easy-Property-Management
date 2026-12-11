"""Slice 3 tests: deterministic remediation, backup gate, idempotency, and support audit actor."""

from __future__ import annotations

from http import HTTPStatus
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

from app.bootstrap.api import create_app
from app.modules.workspace.application.service import LocalConfig, WorkspaceService
from app.platform.actor_context import SupportActor
from app.platform.remediation_registry import (
    RemediationCommand,
    RemediationError,
    execute_remediation,
)


def _create_workspace(tmp_path: Path) -> tuple[Path, Path]:
    config = tmp_path / "workspace-config.json"
    workspace = tmp_path / "workspace"
    config.write_text(json.dumps({"localWorkspacePath": str(workspace)}), encoding="utf-8")
    ws = WorkspaceService(LocalConfig(config, workspace))
    ws.initialize()
    return config, ws.paths.database


def test_local_integrity_endpoints_reject_unknown_action_and_missing_backup(
    tmp_path: Path, monkeypatch
) -> None:
    config, _db_path = _create_workspace(tmp_path)
    monkeypatch.setattr(
        "app.platform.product_migrations.validate_finance_data",
        lambda _conn: (_ for _ in ()).throw(ValueError("FIN-007 conflict")),
    )

    with TestClient(
        create_app(config),
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:8000"},
    ) as client:
        status_res = client.get("/api/workspace/integrity")
        assert status_res.status_code == HTTPStatus.OK
        assert status_res.json()["status"] == "degraded"
        assert status_res.json()["degradedModules"][0]["module"] == "finance"

        bad_action = client.post(
            "/api/workspace/integrity/remediate",
            json={
                "actionId": "finance.arbitrary_sql",
                "targetId": str(uuid4()),
                "expectedTargetRevision": 0,
                "expectedFindingDigest": "0" * 64,
                "approvalReason": "Test",
                "preRemediationBackupRef": "backup-1",
                "idempotencyKey": str(uuid4()),
            },
        )
        assert bad_action.status_code == HTTPStatus.BAD_REQUEST
        assert bad_action.json()["detail"]["code"] == "unsupported_remediation_action"

        bad_finding = client.post(
            "/api/workspace/integrity/remediate",
            json={
                "actionId": "finance.void_superseded_prepaid_check",
                "targetId": str(uuid4()),
                "expectedTargetRevision": 0,
                "expectedFindingDigest": "0" * 64,
                "approvalReason": "Test",
                "preRemediationBackupRef": "backup-1",
                "idempotencyKey": str(uuid4()),
            },
        )
        assert bad_finding.status_code == HTTPStatus.CONFLICT
        assert bad_finding.json()["detail"]["code"] == "pre_remediation_backup_required"


def test_support_actor_scope_records_system_admin_audit_without_impersonating_operator(
    tmp_path: Path, monkeypatch
) -> None:
    config, db_path = _create_workspace(tmp_path)
    app = create_app(config)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:8000"},
    ) as client:
        runtime = app.state.workspace_runtime
        recorder = app.state.audit_recorder
        target_id = str(uuid4())
        idem_key = str(uuid4())
        digest = "a" * 64

        class _FakeFinding:
            def __init__(self) -> None:
                self.target_id = target_id

            def digest(self) -> str:
                return digest

        class _FakePrepaidChecks:
            def __init__(self) -> None:
                self.calls = 0

            def void(self, check_id, cmd, *, expected_revision, on_void, command_context):
                self.calls += 1
                engine = create_sqlite_engine(db_path)
                try:
                    with immediate_transaction(engine) as connection:
                        tx = SimpleNamespace(
                            record_change=lambda **event: recorder.record_change(
                                connection.connection.dbapi_connection, **event
                            ),
                        )
                        on_void(
                            tx,
                            SimpleNamespace(
                                correlation_id=str(uuid4()),
                                committed_at="2026-12-09T00:00:00+00:00",
                            ),
                        )
                finally:
                    engine.dispose()
                return {
                    "id": check_id,
                    "status": "voided",
                    "expectedRevision": expected_revision,
                    "reason": cmd.reason,
                }

        fake_prepaid = _FakePrepaidChecks()
        monkeypatch.setattr(
            "app.platform.remediation_registry.diagnose_finance_prepaid_checks",
            lambda _conn: [_FakeFinding()],
        )

        # Missing backup ref fails closed with 409 pre_remediation_backup_required.
        try:
            execute_remediation(
                RemediationCommand(
                    action_id="finance.void_superseded_prepaid_check",
                    target_id=target_id,
                    expected_target_revision=3,
                    expected_finding_digest=digest,
                    approval_reason="Approved per ticket #42",
                    idempotency_key=idem_key,
                    pre_remediation_backup_ref="   ",
                    consent_reference="ticket-42",
                    support_actor=SupportActor(
                        principal_id="admin-principal-1",
                        admin_operation_id="op-123",
                    ),
                ),
                runtime=runtime,
                prepaid_checks=fake_prepaid,
            )
            raise AssertionError("Expected pre_remediation_backup_required")
        except RemediationError as error:
            assert error.status_code == HTTPStatus.CONFLICT
            assert error.code == "pre_remediation_backup_required"

        # Valid execution records system/admin audit event readable via /api/audit/events.
        outcome = execute_remediation(
            RemediationCommand(
                action_id="finance.void_superseded_prepaid_check",
                target_id=target_id,
                expected_target_revision=3,
                expected_finding_digest=digest,
                approval_reason="Approved per ticket #42",
                idempotency_key=idem_key,
                pre_remediation_backup_ref="point-2026-12-09",
                consent_reference="ticket-42",
                support_actor=SupportActor(
                    principal_id="admin-principal-1",
                    admin_operation_id="op-123",
                ),
            ),
            runtime=runtime,
            prepaid_checks=fake_prepaid,
        )
        assert outcome["replayed"] is False
        assert fake_prepaid.calls == 1

        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute(
                "SELECT actor_kind, actor_reference, action FROM audit_events "
                "WHERE entity_type = 'workspace_remediation' AND entity_id = ?",
                (idem_key,),
            ).fetchone()
            assert row == ("system", "admin:admin-principal-1", "applied")
        finally:
            conn.close()

        # Audit API renders workspace_remediation cleanly without policy errors.
        audit_res = client.get(f"/api/audit/events/workspace_remediation/{idem_key}")
        assert audit_res.status_code == HTTPStatus.OK
        events = audit_res.json()["events"]
        assert len(events) == 1
        assert events[0]["actorKind"] == "system"
        assert events[0]["actorReference"] == "admin:admin-principal-1"
