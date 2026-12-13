# Batch 4 · Inspections, files and intake

2026-12-13 · Base `b45c0037` · [Remediation plan](MODULE_COMPLEXITY_REMEDIATION_PLAN.md) · [Original inventory](MODULE_COMPLEXITY_INVENTORY.md)

## Results

| Module | Flagged definitions | C901 | PLR0912 | PLR0915 | PLR0913 | Warnings before | After |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Inspections | 21 | 13 | 5 | 4 | 10 | 32 | 0 |
| Files | 13 | 5 | 4 | 4 | 9 | 22 | 0 |
| Intake | 18 | 8 | 4 | 6 | 11 | 29 | 0 |
| **Total** | **52** | **26** | **13** | **14** | **30** | **83** | **0** |

The isolated Ruff 0.16.10 scan fell from 294 to 211 warnings at 149 remaining definitions. All remaining findings belong to Batch 5, with 83 complexity, 33 branch, 16 statement and 79 argument warnings. No lint rules, thresholds or exclusions changed.

## Implementation

- **Inspections.** Split `validate_inspection_structure` and `validate_inspection_commands` into column, receipt, revision, event and audit checks. Separated lease eligibility, checklist planning and persistence, evidence checks, comparison planning and finalization from the command writes. Grouped inputs for templates, reports, observations and audits. Extracted work cursor parsing, acknowledgment loading and attention counts.
- **Files.** Separated upload persistence, replay cleanup and failed publication handling. Grouped link inputs in the service and updated the Operator recovery fingerprint caller to use the same link tuple. Split verification of retained bytes from inventory reconciliation and separated structural, link and cleanup validation. Preserved positional and named integrity arguments for S3 materialization.
- **Intake.** Split multipart copying, admission preflight, trusted replay matching, attachment staging, source persistence and commit cleanup. Shared operation recording across new and replayed admissions. Separated retained source, revision, lineage, attachment, operation, duplicate and lifecycle validation. Grouped directory parameters and typed command, audit and projection inputs.
- **Routing.** Split each router by resource. Compared handler names and route decorators in registration order against the base for 22 Inspection, 9 File and 11 Intake endpoints. All matched. No HTTP contract, database schema or operator workflow change required a manual update.

## Focused validation

| Area | Evidence | Result |
| --- | --- | --- |
| Backend | All three module test directories, Operator file, inspection and intake recovery tests and portable S3 backup/restore | 190 passed |
| Inspection | Comparison evidence, concurrent edits, finalization, voided leases, audit integrity and query budgets. Added a pre-transaction check for missing and unexpected report fields. | Passed |
| Files | Missing content, publication rollback, replay cleanup, inventory continuation and portable backup. The final rerun included the expanded named-argument materialization test and the positional backup callback. | 66 passed, overlapping the backend count |
| Intake | Duplicate admission, ordered roles, changed bytes on retry, interrupted writes, supersession, rollback and retained evidence | Passed |
| Browser | 6 Intake and 11 leasing/inspection cases. The first run passed 15. Replaced a retired card class with the Operator note link and matched the current Refresh latest record button. Both retries and the complete focused rerun passed. | 17 passed |
| Contracts and quality | `npm run contracts:check`, lint, format:check, typecheck, Ruff check and format check on 20 Python files, and `git diff --check` | Passed |
| Complexity | Plan's isolated scan and `scripts/check_module_complexity.py --base HEAD` against the base above | Zero in scope and no per-file increase |

No Batch 4 blockers remain. Begin Batch 5 with Maintenance issue filtering and vendor eligibility.
