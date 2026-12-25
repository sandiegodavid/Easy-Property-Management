"""Module-scoped integrity reports, safety classification, and non-PII diagnostics."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
from typing import Literal

from sqlalchemy import select, text

from app.bootstrap.operator_recovery_composition import compose_recovery_bindings
from app.modules.operator.application.recovery_results import receipt_projection
from app.modules.operator.application.recovery_schemas import validate_payload
from app.modules.operator.domain.models import identifier, source_identifier, utc
from app.modules.operator.infrastructure.schema_validation import (
    _latest_recovery_matches,
    _validate_command_identity,
    _validate_recovery_attempt,
    portable_json,
)
from app.modules.operator.infrastructure.sqlalchemy_models import (
    OperatorOperationModel,
    OperatorRecoveryModel,
)

AccessMode = Literal["blocked", "read_only"]

# Financial/computed-total and recovery modules fail closed on both reads and writes
# to prevent displaying skewed totals or deserializing corrupt recovery records.
READ_BLOCKED_MODULES: frozenset[str] = frozenset(
    {"finance", "owner_accounting", "operator_recovery"}
)

MODULE_LABELS: Mapping[str, str] = {
    "finance": "Money",
    "owner_accounting": "Owner rent reports",
    "leases": "Leasing",
    "inspections": "Inspections",
    "maintenance": "Maintenance",
    "tasks": "Tasks",
    "vendors": "Service providers",
    "parties": "Contacts",
    "tenants": "Tenants",
    "portfolio": "Properties",
    "owner_management": "Owner concerns",
    "communications": "Communications",
    "files": "Files",
    "intake": "Intake",
    "ai_governance": "AI assistance",
    "operator_recovery": "Unfinished forms",
    "operator_coverage": "Information review",
}


def access_mode_for_module(module_key: str) -> AccessMode:
    """Return 'blocked' for read-unsafe modules, 'read_only' for safe non-financial modules."""
    return "blocked" if module_key in READ_BLOCKED_MODULES else "read_only"


def label_for_module(module_key: str) -> str:
    """Return plain-language operator UI label for a canonical module key."""
    return MODULE_LABELS.get(module_key, module_key.replace("_", " ").title())


def canonical_digest(payload: object) -> str:
    """Compute a deterministic lowercase SHA-256 hex digest over canonical JSON."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class IntegrityFinding:
    """Bounded, non-PII diagnostic finding for a single Tier 2 module."""

    validator: str
    code: str
    target_kind: str
    target_id: str
    target_revision: int | None
    details: Mapping[str, str | int | bool | None]

    def to_dict(self) -> dict[str, object]:
        return {
            "validator": self.validator,
            "code": self.code,
            "targetKind": self.target_kind,
            "targetId": self.target_id,
            "targetRevision": self.target_revision,
            "details": dict(self.details),
        }

    def digest(self) -> str:
        return canonical_digest(self.to_dict())


@dataclass(frozen=True)
class SuggestedRemediation:
    """Allowlisted deterministic repair bound to an exact inspected finding and revision."""

    action_id: str
    target_id: str
    expected_target_revision: int
    finding_digest: str
    summary: str

    def to_dict(self) -> dict[str, object]:
        return {
            "actionId": self.action_id,
            "targetId": self.target_id,
            "expectedTargetRevision": self.expected_target_revision,
            "findingDigest": self.finding_digest,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class ModuleIntegrityReport:
    """Immutable per-module Tier 2 degradation report (non-PII)."""

    module: str
    access_mode: AccessMode
    diagnostic_code: str
    safe_summary: str
    detected_at_utc: str
    finding_digest: str
    findings: tuple[IntegrityFinding, ...]
    suggested_actions: tuple[SuggestedRemediation, ...]

    @property
    def support_reference(self) -> str:
        return self.finding_digest[:12]

    def to_operator_notice(self) -> dict[str, object]:
        """Bounded non-PII notice safe for Operator bootstrap and UI banners."""
        return {
            "module": self.module,
            "label": label_for_module(self.module),
            "accessMode": self.access_mode,
            "diagnosticCode": self.diagnostic_code,
            "supportReference": self.support_reference,
            "detectedAtUtc": self.detected_at_utc,
        }

    def to_admin_dict(self) -> dict[str, object]:
        """Detailed non-PII diagnostic payload for Admin relay or local CLI/Settings."""
        return {
            "module": self.module,
            "label": label_for_module(self.module),
            "accessMode": self.access_mode,
            "diagnosticCode": self.diagnostic_code,
            "safeSummary": self.safe_summary,
            "detectedAtUtc": self.detected_at_utc,
            "findingDigest": self.finding_digest,
            "supportReference": self.support_reference,
            "findings": [item.to_dict() for item in self.findings],
            "suggestedActions": [action.to_dict() for action in self.suggested_actions],
        }


def _check_recovery_row_invariants(connection, row, bindings, latest_ops) -> None:
    identifier(row["id"])
    payload = portable_json(row["payload_json"])
    if validate_payload(row["form_key"], row["schema_version"], payload) != payload:
        raise ValueError("Recovery payload is not normalized.")
    if row["source_id"] is not None:
        source_identifier(row["source_kind"], row["source_id"])
    _validate_recovery_attempt(row)
    if utc(row["expires_at"]) != utc(row["saved_at"]) + timedelta(days=30):
        raise ValueError("Invalid acknowledged expiry.")
    latest = latest_ops.get(row["id"])
    if latest is not None and (
        latest["resulting_revision"] != row["revision"]
        or not _latest_recovery_matches(row, json.loads(latest["result_json"]))
    ):
        raise ValueError("Recovery state differs from recorded result.")
    binding = bindings.get(row["form_key"])
    if binding is None:
        return
    _validate_command_identity(row, binding)
    if row["attempt_key"] is not None:
        fp_payload = (
            binding.fingerprint_payload(connection, row["source_id"], payload)
            if binding.fingerprint_payload is not None
            else payload
        )
        calculated = binding.fingerprint(row["source_id"], fp_payload, row["attempt_key"])
        if calculated != row["request_fingerprint"]:
            raise ValueError("Recovery attempt no longer matches its saved command.")
    if row["receipt_json"] is not None:
        receipt = portable_json(row["receipt_json"])
        outcome = binding.reader.outcome(connection, row["attempt_key"], family=binding.family)
        if (
            outcome is None
            or receipt != receipt_projection(outcome, binding.result_kind, row["attempt_key"])
            or outcome.action != binding.receipt_action
            or outcome.request_fingerprint != row["request_fingerprint"]
            or (binding.source_kind is not None and outcome.source_id != row["source_id"])
        ):
            raise ValueError("Reconciled recovery lost its original owning receipt.")


def _latest_recovery_operations(connection) -> dict[str, Mapping[str, object]]:
    latest: dict[str, Mapping[str, object]] = {}
    ops = connection.execute(
        select(OperatorOperationModel.__table__).where(
            OperatorOperationModel.entity_type == "operator_recovery"
        )
    ).mappings()
    for op in ops:
        entity_id = str(op["entity_id"])
        if entity_id not in latest or int(latest[entity_id]["resulting_revision"]) < int(
            op["resulting_revision"]
        ):
            latest[entity_id] = op
    return latest


def diagnose_command_recovery(connection) -> list[IntegrityFinding]:
    """Return non-PII diagnostic findings for operator recovery records."""
    findings: list[IntegrityFinding] = []
    bindings = compose_recovery_bindings()
    latest_ops = _latest_recovery_operations(connection)
    rows = connection.execute(
        select(OperatorRecoveryModel.__table__).order_by(OperatorRecoveryModel.id.asc())
    ).mappings()
    for row in rows:
        if row["status"] == "quarantined":
            continue
        try:
            _check_recovery_row_invariants(connection, row, bindings, latest_ops)
        except Exception as error:
            findings.append(
                IntegrityFinding(
                    validator="operator_recovery",
                    code="OPS-RECOVERY-INVALID-RECORD",
                    target_kind="operator_recovery",
                    target_id=str(row["id"]),
                    target_revision=int(row["revision"]),
                    details={
                        "formKey": str(row["form_key"]),
                        "status": str(row["status"]),
                        "sourceId": str(row["source_id"]) if row["source_id"] is not None else None,
                        "hasAttemptKey": row["attempt_key"] is not None,
                        "errorType": type(error).__name__,
                    },
                )
            )
    return findings


def diagnose_finance_prepaid_checks(connection) -> list[IntegrityFinding]:
    """Return non-PII diagnostic findings for scheduled prepaid checks on settled expectations."""
    rows = (
        connection.execute(
            text(
                """
                SELECT item.id AS prepaid_check_id,
                       item.lease_id,
                       item.expectation_id,
                       item.status,
                       expectation.voided_at AS expectation_voided_at,
                       COALESCE(rev.revision, 0) AS rent_ledger_revision,
                       COALESCE((
                           SELECT SUM(allocation.amount_minor)
                           FROM rent_receipt_allocations allocation
                           JOIN rent_receipts receipt ON receipt.id = allocation.receipt_id
                           WHERE allocation.expectation_id = item.expectation_id
                             AND receipt.voided_at IS NULL
                       ), 0) AS active_allocated_minor
                FROM prepaid_checks item
                LEFT JOIN rent_expectations expectation ON expectation.id = item.expectation_id
                LEFT JOIN finance_command_revisions rev
                  ON rev.scope_kind = 'rent_ledger' AND rev.scope_id = item.lease_id
                WHERE item.status = 'scheduled'
                  AND (
                      expectation.voided_at IS NOT NULL
                      OR COALESCE((
                          SELECT SUM(allocation.amount_minor)
                          FROM rent_receipt_allocations allocation
                          JOIN rent_receipts receipt ON receipt.id = allocation.receipt_id
                          WHERE allocation.expectation_id = item.expectation_id
                            AND receipt.voided_at IS NULL
                      ), 0) != 0
                  )
                ORDER BY item.id ASC
                """
            )
        )
        .mappings()
        .all()
    )
    return [
        IntegrityFinding(
            validator="finance_prepaid_check",
            code="FIN-007-SUPERSEDED-SCHEDULED-CHECK",
            target_kind="prepaid_check",
            target_id=str(row["prepaid_check_id"]),
            target_revision=int(row["rent_ledger_revision"]),
            details={
                "leaseId": str(row["lease_id"]),
                "expectationId": str(row["expectation_id"]),
                "activeAllocatedMinor": int(row["active_allocated_minor"]),
                "expectationVoided": row["expectation_voided_at"] is not None,
            },
        )
        for row in rows
    ]


def diagnose_module_findings(connection, module_key: str) -> list[IntegrityFinding]:
    """Run targeted non-PII diagnostics for a single Tier 2 module."""
    if module_key == "operator_recovery":
        return diagnose_command_recovery(connection)
    if module_key == "finance":
        return diagnose_finance_prepaid_checks(connection)
    return []


def suggest_module_remediations(
    module_key: str, findings: list[IntegrityFinding]
) -> list[SuggestedRemediation]:
    """Map known Tier 2 findings to allowlisted deterministic remediation descriptors."""
    suggestions: list[SuggestedRemediation] = []
    if module_key == "finance":
        for finding in findings:
            if finding.validator == "finance_prepaid_check" and finding.target_revision is not None:
                suggestions.append(
                    SuggestedRemediation(
                        action_id="finance.void_superseded_prepaid_check",
                        target_id=finding.target_id,
                        expected_target_revision=finding.target_revision,
                        finding_digest=finding.digest(),
                        summary=(
                            f"Void scheduled prepaid check {finding.target_id} because "
                            f"expectation {finding.details.get('expectationId')} "
                            "is already voided or has active rent receipts."
                        ),
                    )
                )
    elif module_key == "operator_recovery":
        for finding in findings:
            if finding.validator == "operator_recovery" and finding.target_revision is not None:
                suggestions.append(
                    SuggestedRemediation(
                        action_id="operator.reconcile_or_quarantine_recovery_record",
                        target_id=finding.target_id,
                        expected_target_revision=finding.target_revision,
                        finding_digest=finding.digest(),
                        summary=(
                            f"Reconcile recovery record {finding.target_id} to its owning "
                            "committed receipt if present, or quarantine it while preserving "
                            "audit history."
                        ),
                    )
                )
    return suggestions


def build_module_report(
    module_key: str,
    connection,
    *,
    detected_at: datetime | None = None,
) -> ModuleIntegrityReport:
    """Build a bounded, non-PII ModuleIntegrityReport for a failed Tier 2 module."""
    instant = (detected_at or datetime.now(UTC)).astimezone(UTC).isoformat()
    findings = tuple(diagnose_module_findings(connection, module_key))
    suggestions = tuple(suggest_module_remediations(module_key, list(findings)))
    diagnostic_code = f"{module_key}_data_integrity"
    digest_input = {
        "module": module_key,
        "diagnosticCode": diagnostic_code,
        "findings": [item.to_dict() for item in findings],
    }
    finding_digest = canonical_digest(digest_input)
    label = label_for_module(module_key)
    mode = access_mode_for_module(module_key)
    safe_summary = (
        f"{label} data consistency check failed; {label} is paused pending review."
        if mode == "blocked"
        else f"{label} data consistency check failed; {label} is in read-only mode pending review."
    )
    return ModuleIntegrityReport(
        module=module_key,
        access_mode=mode,
        diagnostic_code=diagnostic_code,
        safe_summary=safe_summary,
        detected_at_utc=instant,
        finding_digest=finding_digest,
        findings=findings,
        suggested_actions=suggestions,
    )
