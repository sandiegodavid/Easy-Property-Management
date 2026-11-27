"""Exercise the host timer's packaged worker with synthetic Finance and recovery stores."""

import json
from pathlib import Path
import shutil
import sqlite3
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event

from app.bootstrap import pilot0_backup
from app.modules.finance.application import late_fee_service
from app.modules.finance.tests import test_late_fee_assessments as fee_fixtures
from app.modules.hosted_recovery.infrastructure.nightly_assessment_status import (
    NightlyAssessmentStatusStore,
)
from app.modules.hosted_recovery.tests.test_h05_backup_runner_and_alerting import (
    _setup_workspace_fixture,
)
from app.modules.workspace.infrastructure.hosted_recovery import object_key_for_manifest_ref
from app.platform.sqlite_engine import immediate_transaction


@pytest.mark.parametrize("outcome", ["completed", "failed", "timed_out", "interim"])
def test_host_timer_worker_captures_and_restores_after_finance_outcome(
    tmp_path: Path, monkeypatch, outcome: str
):
    finance = fee_fixtures.LateFeeAssessmentSlice3Tests()
    try:
        finance.setUp()
        original = finance.workspace.paths.root
        workspace_id = finance.workspace.open().workspace_id
        env = _setup_workspace_fixture(tmp_path, workspace_id=workspace_id)
        service = env["service"]
        shutil.rmtree(env["incarnation"])
        shutil.copytree(original, env["incarnation"])
        env["clock"].now = int(finance.eligible_instant.timestamp() * 1000)
        access_database = tmp_path / "control" / "access.sqlite"
        writer_lock = tmp_path / "control" / "writer.lock"
        writer_lock.touch(mode=0o600)
        config = SimpleNamespace(
            workspace_configuration=finance.config,
            access_database=access_database,
            writer_lock=writer_lock,
            maintenance_notice_path=tmp_path / "no-maintenance.json",
        )
        store = NightlyAssessmentStatusStore(
            access_database.parent,
            workspace_id=workspace_id,
            source_generation=1,
            is_current_source=lambda: True,
        )
        with immediate_transaction(env["acc_engine"]) as connection:
            connection.exec_driver_sql(
                "UPDATE access_meta SET subject = 'synthetic', effective_access = 'enabled' WHERE id = 1"
            )
        if outcome in {"failed", "timed_out"}:
            build_finance = pilot0_backup._finance
            expired = False
            monkeypatch.setattr(
                late_fee_service, "monotonic", lambda: monotonic() + (60 if expired else 0)
            )

            def fail_finance(database):
                service = build_finance(database)

                def interrupt(_conn, _cursor, statement, *_args):
                    nonlocal expired
                    if (
                        statement.lower()
                        .lstrip()
                        .startswith("insert into finance_command_operations")
                    ):
                        if outcome == "timed_out":
                            expired = True
                        else:
                            raise ValueError("Injected assessment failure.")

                event.listen(service.unit_of_work.engine, "after_cursor_execute", interrupt)
                return service

            monkeypatch.setattr(pilot0_backup, "_finance", fail_finance)

        pilot0_backup.run_backup(service, config, nightly=outcome != "interim")
        point = service.read_protection_status()
        assert point.protection_state == "healthy"
        assert point.last_verified_at == env["clock"].now
        attempt = store.read()
        assert (attempt.outcome if attempt is not None else "interim") == outcome

        restored_dir = tmp_path / "restored"
        restored_dir.mkdir()
        result = env["backup_engine"].restore_point(
            manifest_ref=object_key_for_manifest_ref(f"manifest:{point.last_point_id}"),
            expected_deployment_id=service.deployment_id,
            expected_scope_kind="operator",
            expected_operator_id=service.operator_id,
            expected_workspace_id=workspace_id,
            destination_dir=restored_dir,
        )
        [filename] = result.database_files
        with sqlite3.connect(restored_dir / filename) as connection:
            assert connection.execute("SELECT count(*) FROM rent_expectations").fetchone()[0] > 0
            count = int(outcome == "completed")
            assert connection.execute("SELECT count(*) FROM late_fee_assessments").fetchone() == (
                count,
            )
            assert connection.execute(
                "SELECT count(*) FROM finance_command_operations WHERE action = 'auto_assess_late_fees'"
            ).fetchone() == (count,)
            assert connection.execute(
                "SELECT count(*) FROM audit_events WHERE action = 'auto_assessed'"
            ).fetchone() == (count,)
    finally:
        finance.doCleanups()


def test_cli_validates_private_inputs_and_store_binding_before_running(tmp_path, monkeypatch):
    env = _setup_workspace_fixture(tmp_path)
    service = env["service"]
    control = tmp_path / "control"
    with env["acc_engine"].connect() as connection:
        binding_id = connection.exec_driver_sql("SELECT binding_id FROM access_meta").scalar_one()
    locator = control / "workspace.json"
    locator.write_text(json.dumps({"localWorkspacePath": str(service.workspace_root)}))
    locator.chmod(0o600)
    configuration = control / "deployment.json"
    configuration.touch(mode=0o600)
    data = {
        "binding": {
            "deployment_id": service.deployment_id,
            "scope": {
                "operator_id": service.operator_id,
                "workspace_id": service.workspace_id,
            },
            "binding_id": binding_id,
            "resource_generation": 1,
            "assignment_revision": 1,
            "access_epoch": 1,
            "registered_origin_id": str(uuid4()),
            "issuer": "firebase:epm-demo",
            "subject": "synthetic",
            "target_origin": "https://operator.example.test",
        },
        "workspace_configuration": str(locator),
        "writer_lock": str(control / "writer.lock"),
        "access_database": str(control / "access.sqlite"),
        "recovery_database": str(control / "recovery.sqlite"),
        "scratch_directory": str(env["scratch"]),
        "backup_proxy_socket": str(control / "backup.sock"),
        "backup_proxy_uid": 0,
        "signing_key": str(control / "key"),
        "signing_key_id": "source-key",
        "central_origin": "https://central.example.test",
        "central_key": "a" * 64,
        "central_key_id": "central-key",
        "central_relay": str(control / "central.sock"),
        "relay_uid": 1000,
        "socket_directory": str(control),
        "gateway_address": "10.0.0.1",
        "listen_address": "10.0.0.2",
    }
    for store in ("access", "recovery"):
        (control / f"{store}.sqlite").chmod(0o600)
    configuration.write_text(json.dumps(data))
    calls = []
    monkeypatch.setattr(pilot0_backup, "DEPLOYMENT_CONFIGURATION", configuration)
    monkeypatch.setattr("sys.argv", ["pilot0_backup", "--nightly"])
    monkeypatch.setattr(
        pilot0_backup,
        "run_backup",
        lambda owner, cfg, **options: calls.append(
            (owner.workspace_id, cfg.backup_proxy_uid, options)
        ),
    )
    pilot0_backup.main()
    assert calls == [(service.workspace_id, 0, {"nightly": True})]

    data["binding"]["scope"]["workspace_id"] = str(uuid4())
    configuration.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="does not match the protected binding"):
        pilot0_backup.main()
    locator.chmod(0o644)
    with pytest.raises(ValueError, match="private input files"):
        pilot0_backup.main()
    assert len(calls) == 1
