# Late-fee workflow follow-up

December 4, 2026. [Delivery checkpoint](#follow-up-delivery-checkpoint) · [FIN-009 contract](../modules/late-fees.md) · [Original verification and findings](../ui/late-fee-workflow-verification-2026-12-04.md) · [Operator manual](../../manual/money.md#late-fees).

## Batch 1 — Clarify assessment and ensure safe scope

| Slice | Improvement | Acceptance |
| --- | --- | --- |
| 1.1 | Clarify final assessment voids in the Operator workflow. Use automatic assessment for eligible charges and waivers for reductions. See the [implementation checkpoint](#final-assessment-void-checkpoint). | Explain the consequence before confirmation and acknowledge the final void after save. Keep the voided charge in history. Automatic assessment skips the rent period. |
| 1.2 | Make scope explicit in Money → Late fees. Owner-scoped links currently open workspace-wide reads and sync. Add named property and lease choices with clear/remove actions and use the same scope in both operations. | An owner-scoped entry pauses sync until a supported property or lease is selected, or the operator explicitly opens the workspace-wide queue. Reuse existing named readers. Paginated and read-only views never trigger a catch-up write. Verify mixed and invalid scope combinations. |
| 1.3 | Separate actual receipt date from assessment date in fee-only, combined and replacement forms. | Show a required actual received date. Reuse a date the operator already entered for this payment. For a replacement, show the predecessor's date as context. Confirm property-local future-date validation and received-date inclusion in reports. |
| 1.4 | Make catch-up observable. The browser drops sync failures, and startup attempts catch-up before readiness. | State what was checked and distinguish no new fees from an incomplete check. Allow a scoped retry without hiding saved fees. Decide whether startup remains a supported trigger. If supported, run a bounded attempt after writable readiness with logging and no blocking dependency on backup. If removed, align the contract and manual with the supported browser and nightly triggers. |

## Batch 2 — Make waivers and payment corrections explicit

| Slice | Improvement | Acceptance |
| --- | --- | --- |
| 2.2 | Label payment targets by property, rental, covered period, accrual dates and remaining amount as appropriate. Make replacement start from original allocations. Support allocating one actual payment to multiple eligible assessments, and consider the same for multiple rent periods in a combined payment using the existing array contracts. | Avoid selecting a different period silently. Show sum applied and remaining balance, require an explicit split and present why a previous target is unavailable. Keep one external receipt per actual payment and preserve predecessor history. Decide whether one operator command should correct both components of a combined payment or whether the two existing correction actions need clearer paired status and confirmation. |
| 2.3 | Distinguish loading, empty and failed states in the combined and replacement payment pickers, waiver status, assessment details and the queue. The Operator workflow assumes read and write access. | Require the current balance and revision before enabling dependent writes. A failed lookup has its own Retry. A page with only settled targets still allows loading more when a cursor exists. Expired cursors offer First results while preserving filters. Keep entered data available after a conflict or uncertain submission. |
| 2.4 | Clarify policy timing and version selection. Lease Details chooses the first active-lifecycle version for actions, while the current summary uses today's date. The calculator uses the rent due date. | Label current, scheduled, expired, superseded and voided rules with their exact dates. Make it clear which version a change or void targets. Explain that older arrears can still use the rule that applied on the due date. Decide whether optional `leaseTermId` is a reference or a scope constraint. Today the form sends `null` and the resolver uses dates only. Document the decision and test the boundary across a term change. |

**Closed product decision (item 5 / slice 2.1).** Keep the current lease-level waiver flow. The option to waive existing unpaid late fees stays selected by default, and the operator can clear it to pause automatic assessment only.

## Batch 3 — Reconcile the views and close verification gaps

| Slice | Improvement | Acceptance |
| --- | --- | --- |
| 3.1 | Improve assessment navigation and distinguish the amount remaining from status. Use named related records and durable list return context. Align the manual with actual entry points. | Return to the prior filters, page, expanded assessment and focus after visiting a linked record. Make counts clear when only part of the queue is loaded. Show actual report source amounts and link the fee directly from a blocked rent-period void when possible. Use Rent periods and the current fee queue labels in the manual. |
| 3.2 | Close the boundary coverage gaps and stabilize the Finance preview fixture. | Use the same controlled property clock for service and HTTP coverage. Exercise queue and related records with slow/error responses, continuation pages, and hosted enablement/status in a disposable environment. |

## Validation matrix

| Area | Required evidence |
| --- | --- |
| Happy paths | Create/change scheduled and effective rules, assess automatically, void an assessment, waive in part and in full, pause-only and bulk, resume, record and correct fee-only and combined payments, follow Home, Income and Outstanding sources. |
| Invalid and unavailable states | No applicable policy, in grace, proration excluded, threshold and cap reached, future suggestion, processing hold, returned rent, voided or paid target, stale date/revision/cursor, and unavailable source. |
| Concurrency and idempotency | Simultaneous rent/fee write, reservation and waiver race, repeated sync, stale confirmation, lost response and recovery before a retry. Verify exact charges and no duplicate receipts. |
| Rollback and persistence | Combined receipt fails atomically, bulk waiver rejects atomically, frozen math and history survive backup/restore, and waived days remain excluded after resume. |
| Bounded reads | Preserve Finance preview and queue query ceilings, verify target paging with a settled-only first page, and avoid a query per row or a workspace-wide sync from a scoped entry. |
| Browser and hosted verification | Chromium at desktop and narrow widths, keyboard/place retention, dark and light themes, simulated degraded reads, nightly outcomes and authorization fences. Hosted delivery qualification stays separate from live payment processor and portal rollout. |

### Final assessment void checkpoint

December 4, 2026. The Operator uses automatic assessment and can waive or permanently void an eligible assessed charge. A manual assessment and replacement screen is outside the Operator workflow. The void confirmation explains the effect on the balance, retained history, and future automatic checks. Finance retains its API contracts and prior replacement lineage. Fee receipt corrections remain available.

Five packaged Chromium tests and three focused Finance tests passed. The browser suite checked the visible warning, its accessible description, the final save message, and lost-response recovery. Build, contract, lint, formatting and type checks passed.

### Follow-up delivery checkpoint

| Slices | Delivered behavior |
| --- | --- |
| 1.2–1.4 | The queue requires a supported property or lease choice from owner-only Money, or an explicit workspace-wide entry. The server respects both filters when supplied. Write-enabled first-page, lease and rent-period views report check outcomes and support scoped retry. Startup no longer attempts catch-up. Enabled hosted nightly catch-up continues. Fee and combined payment forms accept the actual received date. The combined form carries over a date already entered in the rent form. |
| 2.2–2.3 | A fee receipt can allocate across multiple assessments in standalone and combined entry. Replacement starts with the predecessor's assessment and original allocations, with its date shown for reference. The target lists display covered periods, accrual dates and open amounts. Payment and assessment reads offer relevant retry and cursor recovery. A stale write refreshes the ledger while retaining the input. Uncertain writes go through outcome reconciliation. |
| 2.4 | Lease terms label policy timing and provide a named version choice when more than one version can be managed. The optional term ID remains a reference. The due date selects the effective window. |
| 3.1–3.2 | Links from the fee queue restore the server results cursor, the property page containing the assessment, the expanded assessment and link focus. Counts identify partial results. Rent void entry links to the period's fee history. Reporting preserves original fee receipt amounts and links. The HTTP preview regression uses a controlled property clock and checks both edges of the 31-day horizon. |

Combined entry covers one rent period and multiple assessed fees. Existing rent-only entry covers multi-period rent payments. Combined corrections keep the individual receipt actions and show the relationship and correction status. Finance retains separate component totals and history. The lease-level bulk-waiver default and final assessment void decision remain in effect.

Eight packaged Chromium tests and 30 Finance tests passed. The browser run checked owner-only scope, failed catch-up and retry, expired cursors, multi-fee allocations in both payment forms, continuation after an empty replacement-target page, and reporting source amounts and return focus. The hosted status component, 12 backup-runner and recovery tests, and the hosted sync transport test passed. Build, generated contract, Ruff, frontend lint, format and type checks passed. Release verification on an actual hosted workspace is separate.
