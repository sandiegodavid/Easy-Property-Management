"""Local single-operator CLI for inspecting and applying allowlisted Tier 2 remediations."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from uuid import uuid4

from app.bootstrap.communication_context import SQLiteCommunicationContextOperations
from app.bootstrap.operator_recovery import RecoverySourcePorts
from app.bootstrap.operator_support import compose_operator
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.finance.application.prepaid_check_service import PrepaidCheckService
from app.modules.finance.infrastructure.unit_of_work import SQLiteFinanceUnitOfWork
from app.modules.intake.infrastructure.source_reader import SQLiteIntakeSourceReader
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.modules.workspace.application.service import WorkspaceService
from app.platform.remediation_registry import (
    RemediationCommand,
    RemediationError,
    execute_remediation,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=None, help="Path to local workspace config")
    parser.add_argument("--action-id", required=True, help="Allowlisted remediation actionId")
    parser.add_argument("--target-id", required=True, help="Target record UUID")
    parser.add_argument("--expected-revision", type=int, required=True)
    parser.add_argument("--finding-digest", required=True, help="Expected 64-hex findingDigest")
    parser.add_argument("--reason", required=True, help="Approval reason for audit log")
    parser.add_argument(
        "--backup-ref", required=True, help="Verified backup file name or recorded absolute path"
    )
    parser.add_argument("--idempotency-key", default=None, help="Optional UUID idempotency key")
    args = parser.parse_args(argv)

    service = WorkspaceService.from_local_config(args.config)
    runtime = WorkspaceRuntime(service)
    runtime.start()
    try:
        recorder = AuditRecorder(SQLiteAuditRepository(service.paths.database))
        portfolio = SQLitePortfolioContextReader()
        party_operations = SQLitePartyOperations(service.paths.database)
        task_operations = SQLiteTaskTransactionOperations()
        prepaid_checks = PrepaidCheckService(
            SQLiteFinanceUnitOfWork(
                service.paths.database,
                recorder,
                SQLiteLeaseContextReader(portfolio),
                portfolio,
                party_operations,
                task_operations,
            )
        )
        operator_service, *_rest = compose_operator(
            service,
            runtime,
            recorder,
            RecoverySourcePorts(
                portfolio,
                party_operations,
                SQLiteCommunicationContextOperations(task_operations, SQLiteIntakeSourceReader()),
            ),
            allow_writes=True,
        )
        result = execute_remediation(
            RemediationCommand(
                action_id=args.action_id,
                target_id=args.target_id,
                expected_target_revision=args.expected_revision,
                expected_finding_digest=args.finding_digest,
                approval_reason=args.reason,
                idempotency_key=args.idempotency_key or str(uuid4()),
                pre_remediation_backup_ref=args.backup_ref,
            ),
            runtime=runtime,
            prepaid_checks=prepaid_checks,
            operator_service=operator_service,
        )
        print(json.dumps(result, indent=2))
        return 0
    except RemediationError as error:
        print(json.dumps({"code": error.code, "message": str(error)}, indent=2))
        return 1
    finally:
        runtime.stop()


if __name__ == "__main__":
    raise SystemExit(main())
