# Condition inspections and comparisons

## Responsibility and lifecycle

Condition reports preserve pre-move-in and post-move-out evidence for one Lease and its Space. They contain checklist areas, observations, presence/acknowledgment facts and linked evidence. Reusable checklist templates have independent identity and revision.

Draft reports can be edited. Finalized evidence is corrected through a reasoned correction/addendum; the correction remains a draft until explicitly finalized. Prior reports stay retained, with supersession visible. A post report never overwrites the pre baseline. Comparison records preserve operator classifications such as normal wear or possible tenant damage; these do not determine liability or create deposit deductions.

## Command and evidence boundaries

Report create/correct/edit/checklist/acknowledgment/evidence/finalize/comparison commands share one Inspection revision per Lease, independent of Lease and Space revisions. Template commands have per-template revision. Each accepted new Inspection command, including a no-op, advances its scope once and retains an immutable original response. Replay precedes current scope/lifecycle validation.

Report setup snapshots compatible template items alongside explicitly added items. Checklist edits can retain area and observation identities, so a rename or reorder preserves attached evidence. Material draft changes refresh the applicable acknowledgments and preserve the audit trail.

File attachment publication, report association, revision, receipt and audit commit together through a caller-owned File batch. Failed transactions roll back operation-owned content. Receipt lookup never republishes bytes. A draft observation's association may be archived with confirmation and reason; finalized-report evidence remains protected by its owning policy. Archiving draft evidence advances both the link and inspection revisions and resets acknowledgment decisions in the same transaction. The report patch records the archived link ID. The checklist uses `hasRetainedEvidence` to prevent removal even after archival. Only active files appear in the evidence list.

## API and integration

Lease-scoped `/api/leases/{id}/condition-reports` and condition report/template/observation/comparison routes supply the workflows. `/api/inspection-commands/{id}` and `/by-key/{key}` recover original results. The observation-to-report read verifies child membership.

Finalization readiness uses the same validation as the finalization command. The bounded inspection work read joins Lease and property context for the queue in Leasing and previews on Home and Property. Comparison reads expose the current pair, older report pairs, and saved comparison history. An empty review applies to the exact pair it reviewed.

`/api/leases/{lease_id}/condition-evidence/choices` pages finalized observations and recorded comparison items for one Lease. The caller can explicitly include comparison items from superseded reports. The consumer still validates the selected source under its own rules.

Lease detail exposes inspection attention; missing evidence does not block recording actual move-in/out. [Finance](finance.md) explicitly selects finalized evidence for settlement decisions, and [Maintenance](maintenance.md) remains separately authoritative for repair work. Neither comparison nor acknowledgment changes those domains.

## Browser workflow boundary

Inspection browser workflows cover residential/office template/checklist drafts, observations, acknowledgment/finalization, correction/comparison and evidence history. Reports display their Space identity. Acknowledgment uses exactly the walkthrough-active participants. Child deletion recovers original receipts; evidence recovery requires matching-byte reselection. Active evidence includes a metadata/history link; unavailable content has no download action. Archived associations remain in selected file history. Findings do not automatically become deposit deductions; Finance explicitly selects finalized observations or reviewed comparisons. See the [workflow guide](../ui/workflows.md) and [browser validation](../ui/validation.md) for implementation and evidence entry points.

## Implementation map

- [Domain values and invariants](../../application/apps/server/app/modules/inspections/domain).
- [Use cases and application ports](../../application/apps/server/app/modules/inspections/application).
- [HTTP contracts](../../application/apps/server/app/modules/inspections/api).
- [Persistence and source adapters](../../application/apps/server/app/modules/inspections/infrastructure).

Persistence identities below are read from the current models. Column definitions, checks and indexes live in the linked models and the [current baseline](../../application/database/sqlite-migrations/versions/0001_initial_schema.py); update them together.

| Tables | Model definitions |
| --- | --- |
| `inspection_command_operations` | [command_models.py](../../application/apps/server/app/modules/inspections/infrastructure/command_models.py) |
| `condition_reports`, `condition_areas`, `condition_observations`, `condition_report_acknowledgments`, `condition_comparisons`, `condition_checklist_templates`, `condition_checklist_template_items` | [sqlalchemy_models.py](../../application/apps/server/app/modules/inspections/infrastructure/sqlalchemy_models.py) |

## Inspection history and evidence

The current business baseline uses the model-backed definitions above. Schema changes follow the current greenfield scope in the [project lifecycle guide](../PROJECT_LIFECYCLE.md).

| Table | History and integrity |
| --- | --- |
| `condition_reports` | `abandoned` is a retained correction status. Only a correction with a nonblank `abandoned_reason` can use it. The previous finalized report stays current. |
| `condition_observations` | Nullable self-reference `prior_observation_id` identifies the observation on the immediate predecessor report. The owning command checks scope and one-to-one correspondence. `use_prior_evidence` requires that reference and displays the predecessor’s files without republishing bytes. |
| `condition_comparisons` | Nullable `superseded_at` marks a replaced or removed row. Both observation uniqueness indexes apply only to current rows within a report pair. Existing evidence resolves the exact historical classification. Unchanged rows keep their ID. |
| `inspection_command_operations` | Append-only receipts include correction abandonment and the exact pair reviewed by a comparison command, including a review with zero comparisons. |
| `maintenance_issues` | Indexed nullable foreign key `inspection_observation_id` retains the originating observation. The create command requires a finalized observation for the issue’s rental. |
| `tasks` | An Inspection follow-up uses the existing related record columns with kind `condition_observation` and the observation ID. |

Drafts for a voided lease are retained read-only. Readiness, writes, and attachment changes enforce this rule. A report may be drafted before a scheduled walkthrough. Finalization requires the walkthrough and observation dates to be today or earlier in the property's time zone, plus confirmed actual move-out for a move-out report.

## Validation

INSP-001 acceptance was completed on October 12, 2026. The [completed acceptance record](../archive/designs/INSP-001_DESIGN_COMPLETED_2026-10-12.md) records focused results, the validation matrix and check limitations.

- [test_command_readiness.py](../../application/apps/server/app/modules/inspections/tests/test_command_readiness.py).
- [test_contracts.py](../../application/apps/server/app/modules/inspections/tests/test_contracts.py).
- [test_workflow.py](../../application/apps/server/app/modules/inspections/tests/test_workflow.py).

Use the [shared validation matrix](../platform/persistence.md#validation-matrix) when changing this boundary. Browser acceptance is recorded in [browser validation](../ui/validation.md).
