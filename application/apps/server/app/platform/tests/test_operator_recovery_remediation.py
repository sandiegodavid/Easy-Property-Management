"""Slice 6 tests: operator_recovery reconciliation, quarantine, fences, audit, and rollback."""

from __future__ import annotations

from contextlib import closing
from http import HTTPStatus
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app import workspace_audit
from app.bootstrap.api import create_app
from app.modules.workspace.application.service import LocalConfig, WorkspaceService
from app.platform.actor_context import SupportActor
from app.platform.module_integrity import diagnose_command_recovery
from app.platform.product_migrations import validate_latest_schema
from app.platform.remediate_workspace import main as remediate_cli_main
from app.platform.remediation_registry import (
    FINANCE_VOID_ACTION,
    OPERATOR_RECOVERY_ACTION,
    RemediationCommand,
    RemediationError,
    execute_remediation,
)
from app.platform.sqlite_engine import create_sqlite_engine

EXPECTED_ATTEMPT_REVISION = 2
EXPECTED_QUARANTINED_REVISION = 3

_PROPERTY_PAYLOAD = {
    "expectedPropertyRevision": 0,
    "displayName": "Oak Duplex",
    "addressLine1": "101 Oak St",
    "city": "Austin",
    "region": "TX",
    "countryCode": "US",
    "propertyType": "single_family_home",
    "ownerships": [{"ownerKind": "local_operator"}],
}


def _create_workspace(tmp_path: Path) -> tuple[Path, WorkspaceService]:
    config = tmp_path / "workspace-config.json"
    workspace = tmp_path / "workspace"
    config.write_text(json.dumps({"localWorkspacePath": str(workspace)}), encoding="utf-8")
    ws = WorkspaceService(LocalConfig(config, workspace))
    ws.initialize()
    return config, ws


def _prepare_property_recovery(app, *, with_attempt: bool = True) -> tuple[str, str | None]:
    operator = app.state.operator_service
    record_id = str(uuid4())
    operator.save_recovery(
        record_id,
        form_key="portfolio.property.create",
        schema_version=1,
        payload=dict(_PROPERTY_PAYLOAD),
        expected_revision=0,
        idempotency_key=str(uuid4()),
    )
    if not with_attempt:
        return record_id, None
    attempt_key = str(uuid4())
    operator.prepare_attempt(
        record_id,
        attempt_key=attempt_key,
        expected_revision=1,
        idempotency_key=str(uuid4()),
    )
    return record_id, attempt_key


def _snapshot_db(db_path: Path, tmp_path: Path, name: str) -> Path:
    dest = tmp_path / name
    with (
        closing(sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(dest)) as dst,
    ):
        src.backup(dst)
    return dest


def _single_finding(db_path: Path):
    engine = create_sqlite_engine(db_path)
    try:
        with engine.connect() as conn:
            findings = diagnose_command_recovery(conn)
    finally:
        engine.dispose()
    assert len(findings) == 1
    return findings[0]


def test_slice6_branch_a_reconciles_to_authoritative_committed_receipt_and_replays(
    tmp_path: Path,
) -> None:
    config, ws = _create_workspace(tmp_path)
    app = create_app(config)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:8000"},
    ) as client:
        record_id, attempt_key = _prepare_property_recovery(app, with_attempt=True)
        assert attempt_key is not None
        created = client.post(
            "/api/properties",
            json={**_PROPERTY_PAYLOAD, "idempotencyKey": attempt_key},
        )
        assert created.status_code == HTTPStatus.CREATED, created.text

        # Corrupt request_fingerprint on the outcome_unknown record while payload still matches.
        with closing(sqlite3.connect(ws.paths.database)) as db:
            db.execute(
                "UPDATE operator_recovery_records SET request_fingerprint = ? WHERE id = ?",
                ("0" * 64, record_id),
            )
            db.commit()

        runtime = app.state.workspace_runtime
        runtime.recheck_degraded_modules()
        assert "operator_recovery" in runtime.degraded_modules
        report = runtime.degraded_modules["operator_recovery"]
        assert len(report.suggested_actions) == 1
        suggestion = report.suggested_actions[0]
        assert suggestion.action_id == OPERATOR_RECOVERY_ACTION
        assert suggestion.target_id == record_id
        assert suggestion.expected_target_revision == EXPECTED_ATTEMPT_REVISION

        idem_key = str(uuid4())
        cmd = RemediationCommand(
            action_id=OPERATOR_RECOVERY_ACTION,
            target_id=record_id,
            expected_target_revision=suggestion.expected_target_revision,
            expected_finding_digest=suggestion.finding_digest,
            approval_reason="Reconcile drifted recovery fingerprint per ticket #601",
            idempotency_key=idem_key,
            pre_remediation_backup_ref="point-2026-12-25",
            consent_reference="ticket-601",
            support_actor=SupportActor(
                principal_id="admin-principal-6",
                admin_operation_id=str(uuid4()),
            ),
        )
        outcome = execute_remediation(
            cmd,
            runtime=runtime,
            prepaid_checks=app.state.prepaid_check_service,
            operator_service=app.state.operator_service,
        )
        assert outcome["replayed"] is False
        assert outcome["module"] == "operator_recovery"
        assert outcome["recheckCleared"] is True
        assert outcome["result"]["status"] == "reconciled"
        assert outcome["result"]["receipt"]["attemptKey"] == attempt_key
        assert "operator_recovery" not in runtime.degraded_modules

        # Strict schema validation passes cleanly live.
        validate_latest_schema(ws.paths.database)

        # Audit records system / admin:<principal_id> without impersonating operator.
        audit_res = client.get(f"/api/audit/events/workspace_remediation/{idem_key}")
        assert audit_res.status_code == HTTPStatus.OK
        events = audit_res.json()["events"]
        assert len(events) == 1
        assert events[0]["actorKind"] == "system"
        assert events[0]["actorReference"] == "admin:admin-principal-6"

        # Exact replay (even with a newer hosted backup point) returns replayed=True.
        replayed = execute_remediation(
            RemediationCommand(
                action_id=cmd.action_id,
                target_id=cmd.target_id,
                expected_target_revision=cmd.expected_target_revision,
                expected_finding_digest=cmd.expected_finding_digest,
                approval_reason=cmd.approval_reason,
                idempotency_key=cmd.idempotency_key,
                pre_remediation_backup_ref="point-2026-12-26",
                consent_reference=cmd.consent_reference,
                support_actor=cmd.support_actor,
            ),
            runtime=runtime,
            prepaid_checks=app.state.prepaid_check_service,
            operator_service=app.state.operator_service,
        )
        assert replayed["replayed"] is True
        assert replayed["preRemediationBackupRef"] == "point-2026-12-25"
        assert replayed["result"] == outcome["result"]

        # Reusing the same idempotency key for a different action fails closed with 409.
        with pytest.raises(RemediationError) as conflict:
            execute_remediation(
                RemediationCommand(
                    action_id=FINANCE_VOID_ACTION,
                    target_id=str(uuid4()),
                    expected_target_revision=0,
                    expected_finding_digest="a" * 64,
                    approval_reason="Cross-action collision",
                    idempotency_key=idem_key,
                    pre_remediation_backup_ref="point-2026-12-25",
                    consent_reference="ticket-601",
                    support_actor=cmd.support_actor,
                ),
                runtime=runtime,
                prepaid_checks=app.state.prepaid_check_service,
                operator_service=app.state.operator_service,
            )
        assert conflict.value.status_code == HTTPStatus.CONFLICT
        assert conflict.value.code == "remediation_idempotency_conflict"

    # Offline read-only workspace audit passes cleanly on a consistent snapshot.
    snapshot = _snapshot_db(ws.paths.database, tmp_path, "branch-a-snapshot.sqlite")
    checks = workspace_audit.audit(snapshot)
    assert all(c.status in {"passed", "skipped"} for c in checks), checks
    assert any(c.name == "operator_recovery" and c.status == "passed" for c in checks)


def test_slice6_branch_b_quarantines_uncommitted_attempt_and_closes_fence(
    tmp_path: Path,
) -> None:
    config, ws = _create_workspace(tmp_path)
    app = create_app(config)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:8000"},
    ) as client:
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()
        app.state.backup_service.configure_destination(backup_dir)

        record_id, attempt_key = _prepare_property_recovery(app, with_attempt=True)
        assert attempt_key is not None

        # Corrupt request_fingerprint with NO committed domain outcome.
        with closing(sqlite3.connect(ws.paths.database)) as db:
            db.execute(
                "UPDATE operator_recovery_records SET request_fingerprint = ? WHERE id = ?",
                ("f" * 64, record_id),
            )
            db.commit()

        runtime = app.state.workspace_runtime
        runtime.recheck_degraded_modules()
        assert "operator_recovery" in runtime.degraded_modules
        finding = _single_finding(ws.paths.database)

        # Create a verified degraded local backup before remediation.
        backup = app.state.backup_service.create_backup(
            passphrase="correct horse battery staple",
            allow_degraded_capture=True,
        )

        # Execute via local HTTP remediation route.
        res = client.post(
            "/api/workspace/integrity/remediate",
            json={
                "actionId": OPERATOR_RECOVERY_ACTION,
                "targetId": record_id,
                "expectedTargetRevision": finding.target_revision,
                "expectedFindingDigest": finding.digest(),
                "approvalReason": "Quarantine uncommitted corrupt recovery record",
                "preRemediationBackupRef": str(backup.archive_path),
                "idempotencyKey": str(uuid4()),
            },
        )
        assert res.status_code == HTTPStatus.OK, res.text
        body = res.json()
        assert body["module"] == "operator_recovery"
        assert body["recheckCleared"] is True
        assert body["result"]["status"] == "quarantined"
        assert body["result"]["revision"] == EXPECTED_QUARANTINED_REVISION
        assert "operator_recovery" not in runtime.degraded_modules

        # Attempt fence was created and blocks delayed submission using attempt_key.
        with closing(sqlite3.connect(ws.paths.database)) as db:
            fence = db.execute(
                "SELECT recovery_id, form_key, request_fingerprint "
                "FROM command_attempt_fences WHERE attempt_key = ?",
                (attempt_key,),
            ).fetchone()
            assert fence == (record_id, "portfolio.property.create", "f" * 64)

        delayed = client.post(
            "/api/properties",
            json={**_PROPERTY_PAYLOAD, "idempotencyKey": attempt_key},
        )
        assert delayed.status_code == HTTPStatus.CONFLICT

        # Quarantined record is terminal: discard and second remediation fail closed.
        discard_res = client.post(
            f"/api/operator/recovery/{record_id}/discard",
            json={"expectedRevision": 3, "idempotencyKey": str(uuid4())},
        )
        assert discard_res.status_code == HTTPStatus.CONFLICT

        # Strict validation passes live; offline workspace_audit passes on a snapshot.
        validate_latest_schema(ws.paths.database)
    snapshot = _snapshot_db(ws.paths.database, tmp_path, "branch-b-snapshot.sqlite")
    checks = workspace_audit.audit(snapshot)
    assert all(c.status in {"passed", "skipped"} for c in checks), checks
    assert any(c.name == "operator_recovery" and c.status == "passed" for c in checks)


def test_slice6_branch_b_quarantines_corrupt_draft_and_skips_fence_when_receipt_exists(
    tmp_path: Path,
) -> None:
    config, ws = _create_workspace(tmp_path)
    app = create_app(config)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:8000"},
    ) as client:
        draft_id, _ = _prepare_property_recovery(app, with_attempt=False)
        # 2) Corrupt outcome_unknown whose attempt_key ALREADY has a committed receipt,
        #    but payload_json is invalid ('{}') so Branch A cannot reconcile it.
        attempt_rec_id, attempt_key = _prepare_property_recovery(app, with_attempt=True)
        assert attempt_key is not None
        created = client.post(
            "/api/properties",
            json={**_PROPERTY_PAYLOAD, "idempotencyKey": attempt_key},
        )
        assert created.status_code == HTTPStatus.CREATED, created.text

        with closing(sqlite3.connect(ws.paths.database)) as db:
            db.execute(
                "UPDATE operator_recovery_records "
                "SET payload_json = '{\"corruptField\":true}' WHERE id = ?",
                (draft_id,),
            )
            db.execute(
                "UPDATE operator_recovery_records SET payload_json = '{}' WHERE id = ?",
                (attempt_rec_id,),
            )
            db.commit()

        runtime = app.state.workspace_runtime
        runtime.recheck_degraded_modules()
        report = runtime.degraded_modules["operator_recovery"]
        by_target = {item.target_id: item for item in report.suggested_actions}
        assert set(by_target) == {draft_id, attempt_rec_id}

        for target_id in (draft_id, attempt_rec_id):
            suggestion = by_target[target_id]
            res = execute_remediation(
                RemediationCommand(
                    action_id=OPERATOR_RECOVERY_ACTION,
                    target_id=target_id,
                    expected_target_revision=suggestion.expected_target_revision,
                    expected_finding_digest=suggestion.finding_digest,
                    approval_reason="Quarantine corrupt payload",
                    idempotency_key=str(uuid4()),
                    pre_remediation_backup_ref="point-2026-12-25",
                    consent_reference="ticket-602",
                    support_actor=SupportActor(
                        principal_id="admin-principal-6",
                        admin_operation_id=str(uuid4()),
                    ),
                ),
                runtime=runtime,
                prepaid_checks=app.state.prepaid_check_service,
                operator_service=app.state.operator_service,
            )
            assert res["result"]["status"] == "quarantined"

        assert "operator_recovery" not in runtime.degraded_modules
        # No conflicting fence was inserted for attempt_key (which already has a committed receipt).
        with closing(sqlite3.connect(ws.paths.database)) as db:
            fence_count = db.execute("SELECT count(*) FROM command_attempt_fences").fetchone()[0]
            assert fence_count == 0
        validate_latest_schema(ws.paths.database)
    snapshot = _snapshot_db(ws.paths.database, tmp_path, "branch-b-draft-snapshot.sqlite")
    checks = workspace_audit.audit(snapshot)
    assert all(c.status in {"passed", "skipped"} for c in checks), checks
    assert any(c.name == "operator_recovery" and c.status == "passed" for c in checks)


def test_slice6_transaction_rollback_and_conflict_guards(tmp_path: Path) -> None:
    config, ws = _create_workspace(tmp_path)
    app = create_app(config)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:8000"},
    ):
        record_id, _ = _prepare_property_recovery(app, with_attempt=True)
        with closing(sqlite3.connect(ws.paths.database)) as db:
            db.execute(
                "UPDATE operator_recovery_records SET request_fingerprint = ? WHERE id = ?",
                ("1" * 64, record_id),
            )
            db.commit()

        runtime = app.state.workspace_runtime
        runtime.recheck_degraded_modules()
        finding = _single_finding(ws.paths.database)

        # Mismatched digest fails with 409 finding_changed.
        with pytest.raises(RemediationError) as digest_err:
            execute_remediation(
                RemediationCommand(
                    action_id=OPERATOR_RECOVERY_ACTION,
                    target_id=record_id,
                    expected_target_revision=finding.target_revision,
                    expected_finding_digest="b" * 64,
                    approval_reason="Stale digest",
                    idempotency_key=str(uuid4()),
                    pre_remediation_backup_ref="point-1",
                    consent_reference="ticket-603",
                    support_actor=SupportActor("admin-1", str(uuid4())),
                ),
                runtime=runtime,
                prepaid_checks=app.state.prepaid_check_service,
                operator_service=app.state.operator_service,
            )
        assert digest_err.value.status_code == HTTPStatus.CONFLICT
        assert digest_err.value.code == "finding_changed"

        # Mismatched expected revision fails with 409 remediation_conflict.
        with pytest.raises(RemediationError) as rev_err:
            execute_remediation(
                RemediationCommand(
                    action_id=OPERATOR_RECOVERY_ACTION,
                    target_id=record_id,
                    expected_target_revision=99,
                    expected_finding_digest=finding.digest(),
                    approval_reason="Wrong rev",
                    idempotency_key=str(uuid4()),
                    pre_remediation_backup_ref="point-1",
                    consent_reference="ticket-603",
                    support_actor=SupportActor("admin-1", str(uuid4())),
                ),
                runtime=runtime,
                prepaid_checks=app.state.prepaid_check_service,
                operator_service=app.state.operator_service,
            )
        assert rev_err.value.status_code == HTTPStatus.CONFLICT
        assert rev_err.value.code == "remediation_conflict"

        # Simulated mid-transaction failure rolls back recovery, operations, fences, and audit.
        def _boom(_tx, _corr, _at):
            raise RuntimeError("injected audit failure")

        with pytest.raises(RuntimeError, match="injected audit failure"):
            app.state.operator_service.remediate_corrupt_recovery(
                record_id,
                expected_revision=2,
                idempotency_key=str(uuid4()),
                reason="Rollback test",
                on_remediated=_boom,
            )
        with closing(sqlite3.connect(ws.paths.database)) as db:
            row = db.execute(
                "SELECT status, revision FROM operator_recovery_records WHERE id = ?",
                (record_id,),
            ).fetchone()
            assert row == ("outcome_unknown", 2)
            assert db.execute("SELECT count(*) FROM command_attempt_fences").fetchone()[0] == 0


def test_slice6_workspace_audit_detects_inconsistent_quarantined_data_and_cli_works(
    tmp_path: Path, capsys
) -> None:
    config, ws = _create_workspace(tmp_path)
    app = create_app(config)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:8000"},
    ):
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()
        app.state.backup_service.configure_destination(backup_dir)
        record_id, _ = _prepare_property_recovery(app, with_attempt=False)
        with closing(sqlite3.connect(ws.paths.database)) as db:
            db.execute(
                "UPDATE operator_recovery_records "
                "SET payload_json = '{\"corruptField\":true}' WHERE id = ?",
                (record_id,),
            )
            db.commit()
        finding = _single_finding(ws.paths.database)
        backup = app.state.backup_service.create_backup(
            passphrase="correct horse battery staple",
            allow_degraded_capture=True,
        )

    # Run the local CLI outside the server context.
    rc = remediate_cli_main(
        [
            "--config",
            str(config),
            "--action-id",
            OPERATOR_RECOVERY_ACTION,
            "--target-id",
            record_id,
            "--expected-revision",
            str(finding.target_revision),
            "--finding-digest",
            finding.digest(),
            "--reason",
            "CLI quarantine of corrupt draft",
            "--backup-ref",
            str(backup.archive_path),
        ]
    )
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["recheckCleared"] is True
    assert cli_out["result"]["status"] == "quarantined"

    # Valid quarantined workspace passes offline workspace_audit.
    clean_snap = _snapshot_db(ws.paths.database, tmp_path, "cli-clean.sqlite")
    passed_checks = {c.name: c.status for c in workspace_audit.audit(clean_snap)}
    assert passed_checks["operator_recovery"] == "passed"

    # Post-quarantine tampering with the quarantined row fails offline workspace_audit.
    with closing(sqlite3.connect(ws.paths.database)) as db:
        db.execute(
            "UPDATE operator_recovery_records "
            "SET payload_json = '{\"tampered\":true}' WHERE id = ?",
            (record_id,),
        )
        db.commit()
    tampered_snap = _snapshot_db(ws.paths.database, tmp_path, "cli-tampered.sqlite")
    failed_checks = {c.name: c.status for c in workspace_audit.audit(tampered_snap)}
    assert failed_checks["operator_recovery"] == "failed"
