# UI interaction test follow-up — 2026-12-13

This follow-up tracks validation left incomplete in the hosted local browser pass.
It distinguishes reproduced behavior from cases blocked by environment/tool access.
See the [test results report](../ui/interaction-test-results-2026-12-13.md).

**Current incomplete test IDs:** G-01, G-04–G-07, G-09–G-11; H-03, H-06–H-07; P-01, P-03–P-04, P-07–P-08;
O-01; T-01–T-03, T-05; L-01–L-08; M-01, M-03–M-08, M-10–M-11; MT-01, MT-02, MT-05;
PR-01–PR-02; S-01, S-05–S-06; P2-TK-01, P2-TK-02, P2-TK-04, P2-TK-05, and
P2-FL-01. These overall rows still contain a partial, failed, or blocked branch;
their completed and outstanding subcases are listed in the linked report. PR-03 and
PR-04 passed after the latest History and provider work-journal checks.

## Batch 1 — Complete global shell and search branches

### Slice 1.1 — Search and shell

Acceptance criteria:

- Finish search return-to-home navigation and verify keyboard shortcuts from additional
  routes.
- Verify responsive narrow navigation at 320–390 px and desktop overflow behavior.
- Exercise invalid routes and verify the expected fallback.
- Inspect browser console and HTTP outcomes for the shell/search pass.

Validation matrix:

| Area | Required cases |
| --- | --- |
| Happy path | Search results, detail drawer, pagination and return navigation |
| Invalid input | One-character query prompt and invalid route fallback |
| Persistence | Query/archived state in URL across navigation |
| Accessibility | Keyboard shortcut, focus target, narrow/desktop navigation |

### Slice 1.2 — Hosted settings and recovery

Acceptance criteria:

- Verify storage refresh and inspect recovery endpoint status/console output for the
  reproducible unavailable recovery-details state.
- Exercise managed-hosted session controls and maintenance/read-only branches only when
  the target environment provides those states and the action is safe in the test tenant.

Checkpoint: storage refresh completed and rendered Free pilot usage/protection details.
Recovery status refresh remains unavailable without an inline cause; no recovery-mode
controls were rendered. The endpoint/status could not be inspected through the available
browser surface. Theme/refresh persistence, navigation defaults and a stale-revision
preference conflict passed. See [Settings results](../ui/interaction-test-results-2026-12-13.md#s-01s-02--appearance-refresh-navigation-and-preference-conflict).

Validation matrix:

| Area | Required cases |
| --- | --- |
| Happy path | Storage and recovery status available after refresh |
| Failure/retry | Recovery status unavailable, retry response and preserved page state |
| Persistence | Theme selection persists after reload and original setting is restored |
| Security | Session controls use test identities and preserve mounted workspace state |

## Batch 2 — Execute remaining route and workflow matrix

### Slice 2.1 — Domain workflows and nested branches

Acceptance criteria:

- Execute every applicable case in sections 4 and 5 of
  `docs/ui/interaction-test-plan.md` using `[UI-TEST]` records.
- After each case, record pass/partial/fail, branch coverage, reproduction steps for
  failures, expected and actual results, URLs, endpoint/status, console errors, and
  cleanup state in the linked results report.
- Enumerate missing nested branches, cases, and subcomponents in that report.
- Archive or remove all temporary records using supported recovery flows and verify
  appearance, navigation preferences, and unfinished forms against the initial state.

Validation matrix:

| Area | Required cases |
| --- | --- |
| Happy paths | Each route, form, sub-tab, lifecycle action, and linked workflow |
| Invalid combinations | Validation, permission, stale revision, unavailable capability |
| Retry/idempotency | Same-action retry, outcome-unknown and continuation recovery |
| Rollback | Rejected mutation leaves no partial UI or persisted success |
| Persistence | Reload and navigation preserve supported state |
| Backup/restore | Applicable file, archive, and hosted recovery workflows |
| Query behavior | Pagination and bounded result continuation where exposed |

## Checkpoint — 2026-12-13

Completed in the browser so far: G-01 core shell; G-02 query prompt, grouped search,
archived toggle, Space drawer, Owner result, Properties and Tenants cursor pagination;
G-03 one draft autosave/resume/discard path; G-04 theme persistence; G-06 invalid route
fallbacks; G-09 read-only Security panel; H-01 filters and URL sync; H-03 queue keyboard
navigation, urgent prioritization, issue/task detail and return paths, plus dedicated
concern-follow-up linking; H-04 all five
collections with appointment and action pagination; H-05 money snapshot and four
inventory links; and H-07 all occupancy modes, scoped opening, restart and rental-unit
deep links. The recovery refresh was clicked and the unavailable state reproduced.

Still open: remaining domain and cross-cutting workflow cases; mobile/desktop responsive
layouts; controlled workspace-gate, outcome-unknown, maintenance and read-only branches;
unknown-outcome preference retry; recovery-mode flow; full endpoint/status sampling; and
final cleanup/baseline verification. Settings appearance, navigation, AI-disabled views,
storage refresh and preference-conflict checks are recorded. Continue from the first
open case in `docs/ui/interaction-test-plan.md`; add each result to the report
immediately after the case completes. The matrix is not fully covered yet.

## Checkpoint — 2026-12-13 — Properties batch

Completed P-01 status pills, filters, and property typeahead; P-02 property creation validation, office and whole-home layouts, suite controls, timezone, initial occupancy/availability, ownership selection/creation/share validation; and P-04 suite add/edit/archive/restore plus the last-active-suite guard. P-03 loaded all six property tabs and tested Money date validation. P-05 exercised manual occupancy correction, future schedule/reschedule/cancel, and availability date preview. Results and cleanup status are in the linked report.

Remaining property work: P-03 create workflow entry points and route redirects; P-04 lease/concern blocker cases if a seeded safe target exists; P-05 needs-review classification and lease-owned guards; reset `[UI-TEST]` occupancy/availability, restore/archive suites, archive the synthetic property, remove its inline `[UI-TEST] Owner`, and verify recovery drafts are clear. Continue with Owners and subsequent plan sections after this cleanup.

## Checkpoint — 2026-12-13 — Property, owner and task follow-up batch

Completed the P-03 property index redirect, Current/All lease-scope toggle, empty lease-draft validation and discard, and property-linked conversation record. Completed O-01 directory search and Archived-state auto-scope, O-02 all owner tabs and the property-activity/owner-only conversation split, and O-03 identity/contact validation, primary replacement, contact archive/restore, and owner archive blocker. P-05 lease-owned manual occupancy controls were verified on a seeded occupied lease. Task follow-up coverage now includes Scheduled and Overdue filters, Home Waiting synchronization, removal of the follow-up date, reminder state views, acknowledgement/dismissal, and reminder-delete gating. Tenant follow-up completed T-01 roster/search, T-02 creation and duplicate-name defect reproduction, and T-03 profile/contact updates plus tenant-linked task/conversation flows. L-02 draft creation, date-order validation, policy and rent-term updates, and participant add/edit/remove were exercised. Details and remaining branches are in the results report.

## Checkpoint — 2026-12-13 — tenant and lease lifecycle

Completed T-03 contact archive/restore; T-04 scheduled-lease archive blocker and unlinked tenant archive/restore; T-05 shared-role contact reuse and active-role party-archive blocker; and L-03 signing readiness, scheduled participation, valid start-date correction, same-day executed void, draft void, historical-occupancy review, and replacement-draft creation. The historical-signing happy path remains blocked by existing vacancy history on Harbor Offices Suite 100, which was left unchanged. A date correction to Dec 13 also conflicted with an earlier occupancy period; a later Dec 22 correction succeeded.

Continue with remaining Leasing cases, then Money, Maintenance, Providers, Settings, and cross-cutting cases. Use the test-results report as the source of case-by-case status. Keep the synthetic owner/property until dependent workflows finish. Restore synthetic records and the saved-form count before final cleanup; do not mark the interaction matrix complete while any runnable case or pending cleanup remains.

## Checkpoint — 2026-12-13 — inspection draft, completion and correction

L-07 passed pre-move-in inspection launch, draft creation, and the finalized inspection detail view; lease/termination file handling, post-move-out launch, and InspectionWork remain open. L-08 created and finalized a synthetic move-in report, completed a nested observation, created a correction with a required reason, retained version lineage, and finalized the correction. The inspection form had no templates beyond `Start blank`; the move-in date is Dec 22, 2026 while the app date is Dec 13, blocking a realistic move-out comparison fixture. Continue all remaining L-08 branches, L-09 template CRUD, then Money and the rest of the plan. Synthetic lease and inspection records remain pending cleanup. See [results report](../ui/interaction-test-results-2026-12-13.md#l-07--lease-documents-and-inspection-launch).

## Checkpoint — 2026-12-13 — inspection workflows and templates

L-07 verified pre-move-in and post-move-out draft creation, InspectionWork queue states, and the actual-move-out finalization gate. L-08 verified room/unfinished URL filters, observation edit/complete/reopen, participant acknowledgment, correction lineage, print-preview controls, and—after the chooser issue cleared—evidence upload and archive. L-09 verified template create/duplicate/edit/archive/restore, search/applicability filters, and copied checklist preview on a lease with no prior inspection. Template-history controls were not present. One inspection-create saved form initially remained after an automation timeout; the later Recovery cleanup checkpoint records its confirmed discard and zero-form state. The area-copy fixture was archived. Continue with the remaining leasing branches, then Money and subsequent matrix sections. See the [case report](../ui/interaction-test-results-2026-12-13.md#l-07--lease-documents-and-inspection-launch) and [Recovery cleanup checkpoint](#checkpoint--2026-12-13--outcome-unknown-discard-and-recovery-cleanup-verified).

## Checkpoint — 2026-12-13 — Money reporting and rent directory

M-10’s Income & expenses, Security deposits, and Outstanding balances reports rendered. Date validation, period and property-state filters, seven income/expense drill-downs, four deposit account views, and rent/fee balance links passed. The stale-source `409` branch remains untriggered. M-01’s rent groups and filters, including the Voided/timing guard, payment lookup, lease schedule preview, and empty credit validation passed. No financial records changed. The empty credit form was discarded. Recovery still contains three saved forms from earlier cases. Continue with M-02–M-09 and M-11, then Maintenance, Providers, Settings, and cross-cutting cases. Details are in the [test results report](../ui/interaction-test-results-2026-12-13.md#m-10--reports-filters-and-drill-downs).

## Checkpoint — 2026-12-13 — Expense forms and category lifecycle

M-04 exercised expense filters, empty validation, future-date rejection, historical
archived-category selection, context edit, partial and full refunds, refund voiding,
expense voiding, voided filtering, evidence upload/archive/history, duplicate review,
replacement expense/refund, setup return, task handoff, and task completion. M-09
create/edit/archive/restore passed. The blank
expense form omitted the visibly required payee field from its validation summary;
the numbered reproduction and expected/actual result are in the [report](../ui/interaction-test-results-2026-12-13.md#m-04--expense-creation-refunds-voids-and-expense-filters). Duplicate review,
category-change reason, evidence/task handoff, remaining filters, and
M-02/M-03/M-05–M-08/M-11 remain open. The synthetic expense and refunds are
voided; its category is Active again. A finance-fixture lease draft and prior
recovery forms still need cleanup.

## Checkpoint — 2026-12-13 — Rent receipt and charge lifecycle

M-02 partially passed: synthetic partial and multi-period receipts, NSF return,
replacement lineage, rent adjustment creation/void, the future-period missed
guard, and expectation void were verified. The synthetic receipts are voided or
NSF-returned, and the test expectation and adjustments are voided. Remaining M-02
branches include successful mark/clear on an ended unpaid period. M-03 through
M-08 and M-11, the other open domains, and final cleanup remain. The
[results report](../ui/interaction-test-results-2026-12-13.md#m-02--rent-receipts-adjustments-nsf-and-expectation-void)
contains the case detail and validation reproduction.

## Checkpoint — 2026-12-13 — receipt allocation and direct replacement

M-02’s allocation-total guard rejected a USD 100 receipt allocated as USD 99;
`Allocate remaining USD 1.00` brought the form to `Fully Allocated`. A synthetic
USD 100 partial receipt was recorded, voided through **Void & replace payment**,
replaced with its original details prefilled, and the replacement’s predecessor
link verified. Both receipts were voided after the lineage check, restoring the
Jan rent balance. Console errors were empty. Successful missed-review/clear on
an ended unpaid period and replacement from the NSF-return action remain open.
See the [results report](../ui/interaction-test-results-2026-12-13.md#m-02--rent-receipts-adjustments-nsf-and-expectation-void).

## Checkpoint — 2026-12-13 — NSF-origin receipt replacement

M-02’s replacement action on an NSF-returned synthetic receipt prefills its
details and preserves its original allocation. Because the original rent period
was voided during cleanup, the form required reallocating the USD 100 receipt to
the next open synthetic period. The replacement linked back to the NSF receipt
and was voided after verification. Only successful mark/clear on an ended unpaid
period remains in M-02. See the [results report](../ui/interaction-test-results-2026-12-13.md#m-02--rent-receipts-adjustments-nsf-and-expectation-void).

## Checkpoint — 2026-12-13 — M-02 complete

All planned M-02 branches passed, including allocation validation and remaining
allocation, both missed-review decisions, NSF and direct receipt replacement,
adjustment creation/void, and expectation void. A synthetic ended lease supplied
the valid missed-review fixture. Its expectation was voided and the lease was
ended through the normal move-out flow because the UI blocks lease void after
occupancy begins. The test rental shows Vacant; no active rent periods remain.
No M-02 defect was confirmed. See the full [case results](../ui/interaction-test-results-2026-12-13.md#m-02--rent-receipts-adjustments-nsf-and-expectation-void). Continue with M-03 through M-08 and M-11, then remaining plan sections and final cleanup.

## Checkpoint — 2026-12-13 — late-fee sync entry check

Opening `/money?tab=late_fees` triggered automatic assessment and reported four
new fees across seeded leases. The panel also reported nightly assessment status
unavailable; no retry control or detail was visible. These seed-backed fees were
left intact. A synthetic fixed-flat policy and automatic assessment also passed:
the prorated USD 387.10 rent period received a USD 25 fee, and the frozen
calculation steps matched the five-day grace period and selected balance.
Continue the remaining policy formulas/bases, policy version/void, assessment
lease-level waiver/revoke, receipt allocation/void, and combined receipt paths
using synthetic data. Assessment waive/void passed, including required-reason
validation and committed-outcome recovery; the synthetic assessment is voided.
Lease-level waiver create/revoke and policy void also passed with reason and
confirmation gates; the UI confirmed waived intervals remain excluded after
resumption. Those policy/waiver records are no longer active. The overdue
synthetic rent expectation needs final cleanup. A second isolated fixture now
has six overdue weekly rent periods for policy formula/basis and multi-fee
receipt coverage. Initial occupancy classification cannot be backdated; the
lease-signing review supports a past move-in with explicit same-tenancy
confirmation. All four fee formulas and all three bases now have synthetic
assessment coverage, including frozen calculations. Continue policy parameter
guards and fee/combined receipt paths. The threshold-above-rent branch correctly
suppressed an assessment; the per-period minimum raised a USD 5 fee to USD 10.
The active-assessment policy-void guard was observed with the action disabled.
The daily calculation of USD 35 was reduced to the USD 12 period cap. A later
USD 0.01 rent receipt left USD 299.99 and triggered the expected source-drift
warning; the disposable cap assessment was voided after its calculation was
verified. Floor rounding passed: USD 299.99 at 5% yielded USD 14.99. The policy
date overlap message, voiding an unreferenced version, and replacing Version 6
were exercised. Four synthetic fees remain open for fee receipt and combined
receipt paths at that checkpoint. Full observations are in the
[results report](../ui/interaction-test-results-2026-12-13.md#m-03--late-fee-automatic-sync-discovery).

## Checkpoint — 2026-12-13 — M-03 fee receipts

M-03 multi-fee allocation across four rent periods, receipt void and balance
restoration passed. Combined rent/late-fee payment creation linked separate rent
and fee receipts and displayed the rent/fee/total split. The UI requires the
linked receipts to be voided separately; both were voided, restoring USD 299.99
rent due and USD 14.99 fee due. The four synthetic fee balances are open again
after the receipt tests; rent receipts dated Nov 30 and Dec 12 remain active test
records for rounding/source-drift coverage. M-03 policy, formula, basis,
threshold, minimum, cap, rounding, versioning, assessment, waiver, and receipt
branches are exercised. The nightly assessment status still reports unavailable
without details/retry. Continue with M-04 through M-11, then Maintenance,
Providers, Settings, and cross-cutting workflows. Full interaction coverage and
synthetic cleanup are still pending. See the [receipt results](../ui/interaction-test-results-2026-12-13.md#m-03-fee-receipt-allocation-void-and-combined-rentfee-payment).

## Checkpoint — 2026-12-13 — M-04 correction and cross-module branches

Replacement expense, category-change reason validation, category setup jump with
draft restoration, duplicate review and explicit separate-payment choice, expense
task handoff and completion, refund replacement, and evidence upload/archive/history passed.
Property/status/category/payer/date filters and result pagination passed; the
space and lease-scope filters were not rendered. `Clear filters` reset URL state.
The blank expense form omitted the visibly required payee field from its validation
summary (confirmed defect). Active synthetic cleanup is listed in the
[results report](../ui/interaction-test-results-2026-12-13.md#m-04--expense-creation-refunds-voids-and-expense-filters).

## Checkpoint — 2026-12-13 — M-04 linked task completion

Completed synthetic task `84dde139-83c0-4797-8530-d6c2f84c576b` from its detail
page with an outcome note. The completed detail retained the related USD 13.25
expense. `/settings/recovery` showed `0 forms`. The completed task remains as
synthetic history; no permanent deletion was attempted. See the numbered steps
and expected/actual result in the [M-04 report](../ui/interaction-test-results-2026-12-13.md#m-04--expense-creation-refunds-voids-and-expense-filters).
Continue the remaining Money cases, then Maintenance, Providers, Settings, and
cross-cutting workflows.

## Checkpoint — 2026-12-13 — M-05 receipt lifecycle

Deposit queue status/deadline/balance filters, the lease picker, first-receipt
account creation, overage acknowledgement, receipt void and replacement, NSF
confirmation, timeline, and voided history passed. The planned space picker was
not rendered. No seeded payment was changed. Synthetic IDs and balance state are
in the [results report](../ui/interaction-test-results-2026-12-13.md#m-05--deposit-queue-account-creation-receipts-nsf-and-history).
Continue M-06 through M-08 and M-11, then the remaining domains and cleanup.

## Checkpoint — 2026-12-13 — M-06 settlement lifecycle

M-06 exercised settlement eligibility override and editing, deduction evidence
blocking with an expectation source, interest calculation/clear/override, approval,
partial and final refunds, refund void/replacement, all four delivery statuses and
restoration to the original Issued state, notice and
dispute tracking, statement preview, completion, settlement void, and replacement.
Two defects were reproduced: completed results report the gross USD 500 as still
due after the full amount was refunded, and the interest calculator leaves lease
start/end dates blank. The financial stale-review diff passed; file/inspection/expense
evidence, archive, and synthetic cleanup remain open. Native Chrome print preview
was later opened and showed four pages, with pages 3–4 blank except for print
headers/footers. See the detailed
[case results](../ui/interaction-test-results-2026-12-13.md#m-06--deposit-settlement-lifecycle-interest-noticedispute-and-statement).

## Checkpoint — 2026-12-13 — M-07 scheduled checks

Property, lifecycle, printed-date eligibility, payer, and rent-period filters passed.
Two candidate synthetic leases had no eligible payer; those forms were discarded. An
eligible active Birch Townhome lease supported check creation, void/task cancellation,
replacement from voided, deposit, return, and replacement from returned. The successor
`1292d79a-01e2-4513-b32f-0b54705f3cf3` is now Voided; predecessor
`265e97bc-1c8a-4d06-b50f-34903f7c1e1d` remains Replaced, and the original check
`73e25b93-438c-4c38-b986-41d70084fae7` is Voided. The linked test receipt is voided
and the Dec rent balance is restored to USD 1,950 due; the existing USD 100 late fee
is unchanged. Only existing-receipt linking remains open. Its setup is blocked by
contradictory inline guidance versus submission validation, documented with repro
steps in the
[results report](../ui/interaction-test-results-2026-12-13.md#m-07--scheduled-checks).

## Checkpoint — 2026-12-13 — M-08 owner-reported rent

Owner report filters, validation, patch/restore, verification, corrected-report
replacement receipt, rejection, and archive-with-multiple-attachments guard passed.
All three test receipts were voided; rent due is restored to USD 1,950, the existing
USD 100 late fee is unchanged, and Recovery shows 0 forms. Explicit adoption of an
active matching receipt is a confirmed defect: the selector is empty and its submit
error contradicts the selected mode. Owner/property selectors remain absent. Details
are in the [results
report](../ui/interaction-test-results-2026-12-13.md#m-08--owner-reported-rent-and-verification-modes).

## Batch 3 — Prioritized interaction defect remediation

Implement only after review of the reported findings; keep each fix scoped to its
own behavior and preserve the original interaction reproductions.

### Slice 3.1 — P1: report remaining deposit refund accurately

Acceptance criteria:

- Settlement approval, completion, void, and replacement result screens distinguish
  the approved gross refund from the amount still due after recorded refunds.
- A fully refunded settlement consistently displays USD 0.00 remaining wherever
  the label says **Refund due**; preserve the approved gross amount under its own
  label.
- Reproduce and fix the mismatch documented in the M-06 [results](../ui/interaction-test-results-2026-12-13.md#m-06--deposit-settlement-lifecycle-interest-noticedispute-and-statement).

Validation matrix:

| Case | Expected |
| --- | --- |
| No refunds recorded | Due equals approved refund |
| Partial installment | Due equals approved refund minus active refunds |
| Refund voided/replaced | Void restores due; replacement reduces it once |
| Fully refunded, original settlement | Result and detail both show USD 0.00 due |
| Fully refunded, replacement settlement | Result and detail both show USD 0.00 due |

**Status: Implemented (2026-12-14).** Relabeled `refundDue` as `"Approved refund"` in `application/apps/web/src/workflows/saved-item.tsx` and added an explicit `Approved refund` / `Already refunded` / `Refund still due` `MoneyFacts` summary to settlement approval and completion results in `application/apps/web/src/workflows/saved-command.tsx`. Live browser re-verification on `M-06` remains pending.

### Slice 3.2 — P2: prefill interest calculator dates

Acceptance criteria:

- On an interest-bearing lease, the calculator initializes applicable start/end
  dates from the lease/settlement context alongside principal and annual rate.
- Clearing the calculator still clears its computed inputs; manual amount override
  continues to require a reason.
- Reproduce and fix the blank dates documented in the M-06 [results](../ui/interaction-test-results-2026-12-13.md#m-06--deposit-settlement-lifecycle-interest-noticedispute-and-statement).

Validation matrix:

| Case | Expected |
| --- | --- |
| Lease with interest terms | Principal, rate, and applicable dates prefill |
| Calculate and use interest | Day count and amount match the displayed date range |
| Clear calculator | Calculator values clear while independent entered amount behaves as designed |
| Manual amount differs from calculation | Override reason is required and persisted |

**Status: Implemented (2026-12-14).** Updated `finance.deposit_credit.create` initialization in `application/apps/web/src/workflows/money-command.tsx` to prefill `startsOn` (from active receipt date or lease start) and `endsOn` (from move-out date, lease end, or today) whenever `endsOn >= startsOn` (including same-day receipts). Live browser re-verification on `M-06` remains pending.

### Slice 3.3 — P2: identify the required conversation message field

Acceptance criteria:

- Empty conversation submission labels both required fields as Subject and
  Message / notes; no validation message contains an empty field name.
- Leaving only Message / notes blank points to that field; leaving only Subject
  blank points to Subject.
- A valid manual record still saves without sending a message.
- Reproduce the confirmed error in the MT-05
  [results](../ui/interaction-test-results-2026-12-13.md#mt-05-continuation--conversation-link-and-unlink).

Validation matrix:

| Case | Expected |
| --- | --- |
| Both required fields blank | Both named errors appear; no record is created |
| Subject blank, message present | Subject error appears |
| Message / notes blank, subject present | Message / notes error appears |
| Both fields valid | Manual conversation saves; no message is transmitted |

**Status: Implemented (2026-12-14).** Fixed `fieldName` in `application/apps/web/src/workflows/form-feedback.tsx` so `"body"` is only stripped as an HTTP wrapper segment (`Request.body.*`) and maps `"body"` to `"Message / notes"`, eliminating `Choose or enter .` on `communication.create`, `intake.source.admit`, and `intake.source.import`. Live browser re-verification remains pending.

### Slice 3.4 — P2: add the provider property filter

Acceptance criteria:

- Provider directory **More filters** exposes property selection and synchronizes
  it to `propertyId` in the URL.
- Selecting a property narrows providers to those with matching property references;
  clearing the property restores the remaining filter state.
- The filter composes with archive state, category, service, service area, and
  preference filters.
- Confirm whether this control remains part of the provider-directory contract;
  the current UI does not render it despite the plan requirement in PR-01.

Validation matrix:

| Case | Expected |
| --- | --- |
| Select a property | URL includes `propertyId`; result set matches references |
| Combine property and category/service | Both constraints apply together |
| Clear property | Other filters remain and match the URL |
| Property with no references | Stable empty state with clear filters |

**Status: Implemented (2026-12-14).** Added `Property` (`propertyId`) selector inside `More filters` in `application/apps/web/src/workflows/providers.tsx` wired to `list_providers` and URL state.

## Checkpoint — 2026-12-14 — Section 3 UI gaps and test-plan alignment

Implemented remaining Section 3 UI gaps: Lease document `Archive evidence association` link (`lease-documents.tsx` + lease/termination-case ownership verification in `expense-context.tsx`), Provider `propertyId` filter (Slice 3.4 in `providers.tsx` with cursor paging and error retry), Owner-reported rent `propertyId` and `ownerId` filters (`owner-report-context.tsx` with cursor paging and error retry), and Maintenance `reporterPartyId` filter (`maintenance-context.tsx` with hidden duplicate removed, cursor paging, and error retry). Verified `spaceId` filters already exist inside `More filters` on both Expenses and Deposits. Updated test-plan mismatches (`G-04`, `S-01`, `M-10`, `MT-01`, `P2-FL-01`) in `docs/ui/interaction-test-plan.md`. Live browser re-verification remains pending.

### Slice 3.5 — P2: prevent maintenance filter overflow at 320 px

Acceptance criteria:

- At 320 CSS px, all four issue-status checkboxes and labels remain visible without
  document-level horizontal overflow.
- Keep the filter controls usable by pointer and keyboard, with each label associated
  with its checkbox.
- Preserve the current layout at 375 px, 390 px, and desktop widths.
- Reproduce the clipped `Cancelled` label documented in the G-05
  [results](../ui/interaction-test-results-2026-12-13.md#g-05--responsive-navigation-and-horizontal-overflow).

Validation matrix:

| Case | Expected |
| --- | --- |
| 320 px, Issues tab | Document width does not exceed viewport; all four labels visible |
| Toggle each status | Filter selection changes without clipping or horizontal page scroll |
| 375 px and 390 px | No new wrap, clipping, or overflow regression |
| Desktop width | Existing filter layout and status behavior remain intact |

**Status: Implemented (2026-12-14).** Updated `.relationship-filter` in `application/apps/web/src/style.css` from `flex-wrap: nowrap` to `flex-wrap: wrap` with `min-width: 0; max-width: 100%` so the four status checkboxes wrap cleanly at 320 px without horizontal overflow. Live browser re-verification at 320/375/390 px remains pending.

### Slice 3.6 — P2: require a file for file import

Acceptance criteria:

- `Import source evidence` rejects an empty file selection and points to the file
  selector, or explicitly changes its label/contract if a fileless source is intended.
- Preserve the separate `Admit message` workflow for text-only retained messages.
- Enforce the documented 20-file and 100 MiB combined limits and expose a clear
  `source_attachment` / `raw_source` role for each selected file.
- Reproduce the zero-file success in the P2-TK-05
  [results](../ui/interaction-test-results-2026-12-13.md#p2-tk-05--file-import-empty-selection-and-chooser-limit).

Validation matrix:

| Case | Expected |
| --- | --- |
| No file selected | Import rejected; no retained-source record is created |
| One or twenty files within limits | Import accepted; role is independently selectable for each file |
| Twenty-one files | Import rejected before persistence with a file-count explanation |
| Combined size above 100 MiB | Import rejected before persistence with a size explanation |
| Recovered draft | Same ordered file manifest and SHA-256 bytes required before replay |

**Status: Implemented (2026-12-14).** Added a preflight `intakeFiles.length === 0` guard in `application/apps/web/src/workflows/command.tsx` so `intake.source.import` rejects empty file selection before submitting. Live browser re-verification on `P2-TK-05` remains pending.

### Slice 3.7 — P2: link open concern tasks consistently from Home

Acceptance criteria:

- An unresolved concern row in Home Needs action exposes `View follow-up task` when
  it has an Open task listed in the concern's **Follow-up tasks** section, whether
  that task was created through the dedicated concern-follow-up form or the generic
  task form with the concern selected as its related record.
- The link targets an Open child task. When several are Open, apply a stable,
  documented selection rule or expose the available tasks without hiding them.
- When no Open child task remains, hide the link; completing or cancelling one task
  must not hide another Open child task.
- Reproduce the mismatch in the H-03
  [results](../ui/interaction-test-results-2026-12-13.md#h-03--work-queue-sub-tabs-and-keyboard-navigation).

Validation matrix:

| Case | Expected |
| --- | --- |
| One Open task created by dedicated concern workflow | Home concern row links to that task |
| One Open task created by generic task form, related to concern | Home concern row links to that task |
| Dedicated task completed while generic linked task stays Open | Home continues to expose the remaining Open task |
| Multiple Open child tasks | Stable selection or clear access to each Open child |
| All child tasks completed/cancelled | Home concern row has no active follow-up link |

**Status: Implemented (2026-12-14).** Updated `SQLiteOwnerConcernAttentionReader` in `application/apps/server/app/modules/owner_management/infrastructure/attention_reader.py` so `child_count` and `_children` include any open or in-progress non-deleted task with `related_entity_type == "owner_concern"` and `related_entity_id == concern.id`, ranked deterministically (`needs_action` first, then `sort_priority`, `sort_at`, `id`), while keeping `waiting` classification gated on explicit `OwnerConcernFollowUpOperationModel` operations. Updated `application/apps/server/app/modules/owner_management/tests/test_attention_reader.py` to cover dedicated vs. generic linked tasks, completed/cancelled transitions, and multi-task ordering (`18 passed`). Live browser re-verification on `H-03` remains pending.

## Checkpoint — 2026-12-14 — Slice 3.7 concern follow-up linking

Implemented consistent Home concern child-task exposure for Slice 3.7 in `owner_management/infrastructure/attention_reader.py` with passing unit/projection tests (`test_attention_reader.py`), `ruff check`, `ruff format --check`, and `check_module_complexity.py`. Next: re-verify `H-03` in the hosted browser environment or continue with the remaining Slice 3.x remediation items.

### Slice 3.8 — P2: make follow-up Due state observable and stable

The `followUps=true&state=due` UI filter is present, but live coverage cannot reliably
produce a matching item: current classification marks a follow-up `due` only when its
timestamp equals the server's current instant, then classifies it as `overdue` as soon
as that instant passes. Define a stable due window and keep the boundary semantics
consistent across task detail, Home, and the directory filter.

Acceptance criteria:

- Document an unambiguous definition for `scheduled`, `due`, `overdue`, and
  `unscheduled`, including date/time-zone boundaries.
- A task can remain in the Due state for a useful, deterministic interval that an
  operator can observe and the browser can test.
- Task detail, Home Waiting, and `/tasks?followUps=true&state=...` agree on the state.
- Provide a deterministic clock seam for boundary validation; do not rely on exact
  equality with a live wall-clock instant.
- Reproduce the current limitation in the P2-TK-02
  [results](../ui/interaction-test-results-2026-12-13.md#p2-tk-02--waiting-context-and-home-synchronization).

Validation matrix:

| Case | Expected |
| --- | --- |
| Future follow-up within the chosen due window | Detail, Home and `state=due` agree |
| Follow-up passes the due window | All views transition consistently to overdue |
| Follow-up on local-day boundary across time zones | State matches the documented zone rule |
| No follow-up timestamp | `state=unscheduled` returns the task |
| Clock-controlled boundary checks | Scheduled → Due → Overdue is deterministic |

### Slice 3.9 — P2: keep preflight file mismatch out of outcome-unknown

While resuming an `intake.source.import` draft, selecting the same number of files
in the wrong order and submitting entered `Submission needs checking`. Check
submission reported that the command outcome was still unknown, and retrying the
same submission left the status unchanged. The original bytes in the saved order
later succeeded after **Fix and continue**. A file-hash mismatch is a deterministic
client-side preflight failure; it should preserve the draft and provide a direct
reselection message without suggesting that the server may have committed it.

Acceptance criteria:

- Wrong-order and wrong-content reselection is rejected with a specific validation
  message before a command attempt is registered or sent.
- The form remains editable and preserves its saved payload and per-file roles;
  no `Submission needs checking` state is shown for a local hash/count mismatch.
- Reselecting the exact files in the original order allows one import and preserves
  each file's role and position.
- True transport interruption after dispatch still uses `Check submission` and
  idempotent `Retry same submission`; reconciliation does not create duplicates.
- The browser test report records any HTTP status and console output available.

Validation matrix:

| Case | Expected |
| --- | --- |
| Same number of files, reversed order | Inline manifest mismatch; no command attempt or new source |
| Same order, one different file | Inline SHA-256 mismatch; draft and role choices preserved |
| Fewer files than saved manifest | Reselect-every-original-attachment message; no unknown state |
| Original files, original order | One Ready source with matching attachment order and roles |
| Actual post-dispatch transport interruption | Check/retry resolves the original idempotent command without duplicates |

**Status: Implemented (2026-12-14).** Moved ordered SHA-256 manifest validation for `intake.source.import` into the preflight `onSubmit` path in `application/apps/web/src/workflows/command.tsx` (before `controller.submit(dispatch)`) so wrong-order or missing files on resumed drafts fail inline instead of entering `outcome_unknown`. Live browser re-verification on `P2-TK-05` / `G-08` remains pending.

### Slice 3.10 — P2: remove the trailing blank inspection print page

Chrome print preview produced two pages for a finalized one-room, one-observation
inspection with photo previews and report/observation notes unchecked. Page 1 held
the report; page 2 contained only the print header and footer. Reproduce this in the
L-08 [results](../ui/interaction-test-results-2026-12-13.md#l-08--inspection-walkthrough-observation-correction-and-finalization).

Acceptance criteria:

- A short finalized inspection prints without an empty trailing page.
- Long reports, optional notes, and photo previews paginate only when content
  exceeds the printable page area; no content is clipped or dropped.
- Browser print preview and saved PDF page counts match the rendered report content.
- Canceling print preview leaves the inspection unchanged.

Validation matrix:

| Case | Expected |
| --- | --- |
| One room and one observation; optional checkboxes off | One content page and no blank trailing page |
| Optional report and observation notes on | Notes appear once; no empty extra page |
| Photo previews enabled with attachments | Photos paginate with their observation without clipping |
| Multi-room report spanning pages | All content appears in order with no blank intermediate or trailing pages |
| Cancel print preview | No file is saved and the report remains unchanged |

**Status: Implemented (2026-12-14).** Replaced `visibility: hidden` + `position: absolute` print rules in `application/apps/web/src/style.css` (`@media print` for `.deposit-print-sheet`) with `display: none !important` on non-sheet/non-ancestor elements, ancestor layout resets, and `position: static` on `.deposit-print-sheet` so hidden page content no longer reserves phantom height that produced blank trailing pages (also addresses the shared `.deposit-print-sheet` root cause in Slice 3.15). Live browser print preview re-verification remains pending.

### Slice 3.11 — P2: preserve the registered form payload when resolving contact references

The tenant contact-removal workflow exposes a replacement for role preferences
that point to the contact being removed. Entering that resolution causes autosave
to report `Recovery payload does not match the registered form.` The removal then
cannot complete. Reproduction and cleanup are documented in the T-03
[results](../ui/interaction-test-results-2026-12-13.md#t-03--contact-removal-and-restoration-follow-up).

Acceptance criteria:

- A valid preferred-contact replacement is accepted and persisted by autosave and
  by resumed-form recovery without a payload-schema mismatch.
- Removing the referenced contact updates the preference to the selected active
  contact and archives the selected contact in one consistent workflow.
- Invalid/missing replacement choices are reported inline without losing the
  user's form input or creating a partial contact/preference change.
- A contact without references remains removable and restorable through the
  existing flow.

Validation matrix:

| Case | Expected |
| --- | --- |
| Replace tenant preferred contact, then remove old contact | Preference resolves to the selected active contact; old contact is archived |
| Save, resume, and continue the reference-resolution form | Values and role/record references restore exactly |
| Missing or invalid replacement | Inline validation; no autosave schema error or partial mutation |
| Contact has no referencing preferences | Existing archive/restore behavior remains intact |

**Status: Implemented (2026-12-14).** Relaxed `ReferenceResolution` in `application/apps/server/app/modules/operator/application/identity_forms.py` so incomplete autosave drafts are accepted (while still rejecting contradictory `clear=True` + `replacementContactMethodId` or non-tenant `expectedTenantRevision`), updated `application/apps/web/src/workflows/identity.tsx` to prefill tenant preferred-contact reference resolutions and auto-populate `expectedTenantRevision` when `role === "tenant"`, and added draft validation tests in `application/apps/server/app/modules/operator/tests/test_identity_recovery.py` (`29 passed`). Live browser re-verification on `T-03` remains pending.

## Checkpoint — 2026-12-14 — Batch remediation for 1.1 and 1.3–1.8

Implemented fixes for summary items 1.1 (`G-05` / Slice 3.5), 1.3 (`P-03` property-scoped `maintenance.issue.create` preselecting `propertyId`/`spaceId` in `work-command.tsx`), 1.4 (`P-08` calendar-month `+6 months` preset via `addMonthsToIsoDate` in `coverage.tsx`), 1.5 (`T-02` duplicate tenant name matching including word-boundary prefixes like `"Maya Chen"` → `"Maya Chen (Demo)"` and archived parties in `tenant-create.ts`), 1.6 (`T-03` / Slice 3.11), 1.7 (`L-08` / Slice 3.10), and 1.8 (`M-04` including `Merchant / payee name` in `finance.expense.create` blank-form validation summary when no provider is selected in `command.tsx` + `form-feedback.tsx`). Next: re-verify in live browser and continue remaining Slice 3.x items.

### Slice 3.12 — P2: align lease rent readiness with schedule preview

On synthetic signed lease `d8cf3863-f893-427d-aa56-ec739e3cde0d`, the lease
detail says no active rent periods are recorded and identifies Dec 22, 2026 as
the first missing date. Its linked synchronization preview lists active Jan–Apr
2027 periods and says there are no new charges through Apr 30. The test did not
confirm synchronization, and no rent records changed. This is a cross-view
consistency observation whose cause is not yet established; see the numbered
reproduction in the M-01 [results](../ui/interaction-test-results-2026-12-13.md#m-01--rent-groups-filters-payment-lookup-and-lease-context).

Acceptance criteria:

- The lease readiness summary and synchronization preview use the same rent
  period scope and clearly identify the missing Dec 22–31 period alongside
  future periods already recorded.
- A preview with no new periods explains why the lease readiness summary still
  offers **Update rent schedule**.
- No duplicate expectations are created when the preview has no new charges.
- Changes to readiness wording are verified against leases with zero, partial,
  complete, and voided-only schedules.

Validation matrix:

| Case | Expected |
| --- | --- |
| No rent periods recorded | Both views identify all missing periods consistently |
| Voided first period plus active future periods | Both views distinguish voided, active, and uncovered periods |
| Preview reports no new charges | No duplicate periods; readiness state has a clear explanation |
| Complete schedule through the lease end | Readiness is up to date and no missing-period action is offered |

**Status: Implemented (2026-12-14).** Updated lease rent schedule readiness wording in `application/apps/web/src/workflows/leasing.tsx` so terms with `coveredThrough === null` and `hasPeriods === true` display `"Rent coverage starts later in this term."` instead of `"No active rent periods recorded."`. Live browser re-verification on `M-01` remains pending.

## Checkpoint — 2026-12-14 — Secondary UX/recovery fixes (L166–L170)

Implemented fixes for summary Section 2 items L166–L170: `Save and leave` stuck-dirty resolution in `recovery.ts` (`saveLoop` publishes `draft: "saved"` when `canonicalRequest(payload) === acknowledged`), `categoryId` / `expectedCategoryRevision` validation wording in `form-feedback.tsx`, Slice 3.12 lease rent readiness wording in `leasing.tsx`, `owner_concern.patch` blank summary/description validation in `command.tsx`, and reading synchronous `form.getValues("data")` inside `onSubmit` in `command.tsx` to avoid stale-closure double submits. Live browser re-verification remains pending.

### Slice 3.13 — P2: search rent receipts by reference

The interaction plan requires `RentPaymentLookup` to find receipts by reference,
date, or amount. On the tested lease-scoped Money view, **Find a payment** exposes
amount, received-date range, and record status only. Amount-only and date-only
searches passed; there is no reference control. See the M-01
[results](../ui/interaction-test-results-2026-12-13.md#m-01--rent-groups-filters-payment-lookup-and-lease-context).

Acceptance criteria:

- Add a reference search control if the payment-reference contract calls for
  this lookup, and document its normalization and matching rules.
- Preserve amount, date-range, and status filtering and keep all criteria in the
  lease scope.
- Return exact and partial reference matches with stable empty results.
- If reference lookup is intentionally unsupported, revise the plan and help
  copy so they describe the supported fields consistently.

Validation matrix:

| Case | Expected |
| --- | --- |
| Exact payment reference | Matching receipt appears within lease scope |
| Partial or differently cased reference | Matching follows the documented normalization rule |
| Reference plus amount/date/status | Criteria compose without widening scope |
| No matching reference | Clear empty state; no mutation |

**Status: Closed — plan aligned (2026-12-14).** `GET /api/rent-receipts` (`listRentReceipts`) has no reference query parameter and `RentPaymentLookup` explicitly scopes search to amount, received date, and record status. Updated `M-01` in `docs/ui/interaction-test-plan.md` to match the contract.

### Slice 3.14 — P1: make explicit owner-report receipt adoption selectable

M-08 duplicate detection finds an active receipt matching an owner report, but the
**Start explicit adoption review** route has no candidates in its existing-receipt
selector. Submitting with the visible **Link an existing receipt** mode selected
then reports “Choose exactly one receipt verification mode.” The test report and
matching receipt were rejected/voided afterward, so no active financial mutation
remains. See the numbered [M-08 reproduction](../ui/interaction-test-results-2026-12-13.md#m-08--owner-reported-rent-and-verification-modes).

Acceptance criteria:

- The matching active receipt is present and selectable in explicit adoption review.
- The review mode remains selected through saved-form recovery and submission.
- Adopting the receipt links it to the owner report without creating a second receipt
  or applying duplicate rent income.
- A missing or ineligible candidate produces a clear, mode-specific explanation and
  does not fall through to a contradictory “choose exactly one mode” error.
- The report, receipt, and rent expectation show consistent linked status and totals.

Validation matrix:

| Case | Expected |
| --- | --- |
| One matching active receipt | It appears in the picker and can be adopted once |
| No matching receipt | The user sees a clear empty state and cannot submit |
| Candidate is voided or otherwise ineligible | It is excluded with an explanatory message |
| Save and resume adoption review | Selected mode, candidate, note, and confirmation recover correctly |
| Retry after successful adoption | No second receipt or duplicate financial effect |

**Status: Implemented (2026-12-14).** Updated `existingReceiptId` candidate matching in `application/apps/web/src/workflows/money-command.tsx` to match server `_compatible` eligibility strictly (active, USD, same lease, date, amount, owner, payment method, label, masked reference, and payment note — with no incompatible fallback), added an explicit empty-state alert and submission block in `ownerVerificationProblem` (`owner-report-context.tsx`) when no eligible receipt exists, and fixed mode validation so switching from a resumed `create` draft to `existing` mode does not trigger a contradictory `"Choose exactly one receipt verification mode."` error. Live browser re-verification on `M-08` remains pending.

### Slice 3.15 — P2: remove trailing blank deposit statement pages

Chrome's native print preview for a completed synthetic deposit statement reports
four pages, but pages 3–4 contain only print headers and footers. The browser print
dialog was canceled without saving a file. See the numbered [M-06 print reproduction](../ui/interaction-test-results-2026-12-13.md#m-06--deposit-settlement-lifecycle-interest-noticedispute-and-statement).

Acceptance criteria:

- A short completed settlement statement previews without blank trailing pages.
- Longer statements paginate only when statement content requires another page.
- No statement content, refund row, or notice detail is clipped or omitted.
- Canceling print preview leaves the settlement unchanged.

Validation matrix:

| Case | Expected |
| --- | --- |
| Completed statement with two refunds | Print preview has no empty trailing pages |
| Longer statement with additional activity | Pages contain statement content without clipping |
| Cancel print preview | No file is saved and the settlement remains unchanged |

**Status: Implemented (2026-12-14).** Addressed by the shared `.deposit-print-sheet` `@media print` fix in `application/apps/web/src/style.css` (Slice 3.10) replacing `visibility: hidden` + `position: absolute` with `display: none !important` on non-sheet elements and `position: static`. Live browser print preview re-verification on `M-06` remains pending.

## Checkpoint — 2026-12-14 — Batch remediation for 1.9–1.16

Implemented fixes for summary items 1.9 (`M-06` / Slice 3.1), 1.10 (`M-06` / Slice 3.2), 1.11 (`M-06` / Slice 3.15 via shared `.deposit-print-sheet` print CSS), 1.12 (`M-07` scheduled-check inline hint aligned with server validation in `receipt-fields.tsx`), 1.13 (`M-08` / Slice 3.14), 1.14 (`MT-05`/`P2-TK-04`/`P2-TK-05` / Slice 3.3), 1.15 (`P2-TK-05` / Slice 3.6), and 1.16 (`P2-TK-05`/`G-08` / Slice 3.9). All 16 confirmed defects (1.1–1.16) from `interaction-test-results-2026-12-13-summary.md` now have code fixes implemented; live browser re-verification remains pending.

## Checkpoint — 2026-12-13 — M-11 renewal deposit carry-over

The synthetic Maple House renewal path passed through option exercise, successor
draft/signing, USD 2,150 transfer-out/in, and transfer void. The successor was voided
and the test decision corrected to Withdrawn; active deposit balances returned to
their prior state, with test entries retained as voided audit history. The requested
workspace restart/reopen check is not run: the local-test Operator has no configured
off-host backup path, and the repository rule prohibits restart without a fresh
verified off-host backup. Continue with remaining runnable Maintenance, Providers,
Settings, and cross-cutting cases. See the [M-11 report](../ui/interaction-test-results-2026-12-13.md#m-11--deposit-carry-over-restart-regression).

## Checkpoint — 2026-12-13 — MT-01 maintenance filters

MT-01 filter and sort behavior was exercised across search, all sort choices,
category/priority, property/rental, reporter role/subject kind, reported/appointment
date ranges, evidence, linked expense, and active-task filters. Query strings and
matching/empty results agreed with the selected values; the synthetic issue was not
mutated. The directory exposes no pagination for its nine visible rows. Two
plan-to-UI gaps are documented: clean load selects all four statuses instead of the
plan's Open/In progress default, and no `reporterPartyId` selector is available.
HTTP status and browser-console checks remain unobserved. Continue with MT-02 through
MT-05, Providers, Settings, and the still-open Home, Leasing, Money, and cross-cutting
branches; full matrix coverage and cleanup remain incomplete. See the [MT-01 report](../ui/interaction-test-results-2026-12-13.md#mt-01--maintenance-issue-filters-sort-and-status).

## Checkpoint — 2026-12-13 — MT-02 issue lifecycle and MT-03 quotes/assignments

MT-02 covered synthetic issue creation and required-field validation, conditional
category detail, reporter role switching/correction, Start work/Return to open,
Resolve/Reopen/Cancel/Reopen, and confirmation/reason guards. Archived reporter
selection remains unavailable in the current fixture. MT-03 covered quote
withdrawal, decline, replacement lineage, the no-Official-ID block, an Avoid
provider's confirmation and reason gate, assignment from a quote, reassignment,
and assignment ending. Quote/assignment evidence upload and browser console/HTTP
observability remain open. The synthetic issue and Avoid provider are retained for
MT-04/MT-05 and Provider checks, then cleanup. Continue with appointments, cost and
expense links, work journal, follow-up tasks, conversations, and owner concerns.
See the [MT-02/MT-03 results](../ui/interaction-test-results-2026-12-13.md#mt-02--issue-creation-editing-reporter-correction-and-lifecycle).

## Checkpoint — 2026-12-13 — MT-04 appointment, cost and journal workflows

Appointment create, reschedule, completion, cancellation, tenant entry notice, and
Home calendar sync were exercised. Validation confirmed that changed times need a
reason, entry notices need a sent timestamp, future completion needs explicit
confirmation, and cancellation needs confirmation plus reason. Cost context create,
void, same-kind replacement, variance display, and a paid Finance expense link/unlink
were exercised; unlink cleared only the maintenance association and left the Finance
expense Active. Voiding it exposed **Review replacement link**, and the replacement
transfer form moved the issue association to a new active synthetic expense. The
journal accepted a provider report linked to an ended assignment, saved a verified
completed-work outcome, then corrected it with a reason and preserved the original as
superseded history. A closed-issue journal entry required Historical entry confirmed.
Follow-up-required Yes was saved, an open High priority task was linked, and an
inbound Email conversation was recorded and linked; the UI confirmed no message was
sent. The issue file upload and archive association now pass using a synthetic file;
browser console and HTTP status checks remain open. Synthetic children remain for
follow-up and cleanup. See the [MT-04 results](../ui/interaction-test-results-2026-12-13.md#mt-04--appointments-costs-paid-expense-link-and-work-journal).

## Checkpoint — 2026-12-13 — MT-04 closed-issue and expense-link branches

Resolved the synthetic Faucet leak issue and verified the historical journal entry
confirmation gate; saved a `[UI-TEST]` historical note and left the fixture Resolved.
The voided linked Finance expense displayed **Review replacement link** after a
replacement was recorded. Confirmed the explicit transfer checkbox, and the active
replacement now appears on the maintenance issue. The replacement and voided source
expense remain for cleanup. MT-04's runnable branches, including evidence
upload/archive, are covered; console/HTTP observability remains open. See the
[MT-04 report](../ui/interaction-test-results-2026-12-13.md#mt-04--appointments-costs-paid-expense-link-and-work-journal).

## Checkpoint — 2026-12-13 — MT-05 concern directory filters

All five concern queues, four statuses, four priorities, owner/property/type/subject
filters, task/conversation presence filters, inclusive recorded-date bounds, and the
nested Lease period → Tenant selector were exercised. The seed tenant had no linked
concern, as expected. No concern record was changed. Filter results can briefly lag
their URL updates, so result assertions now wait for the list to settle. Concern
create/duplicate/lifecycle/task-review/conversation/evidence branches, reversed-date
guard verification, and HTTP/console observability remain open. See the
[MT-05 results](../ui/interaction-test-results-2026-12-13.md#mt-05--owner-concern-filters-and-nested-scope).

### MT-05 checkpoint — creation and duplicate review

The Lease concern form revealed the required rental and signed lease-period
selectors. Submitting a subject matching an existing concern opened the duplicate
candidate review. **Keep as a separate concern** required both a confirmation and a
reason; the separately labeled test record was saved as
`c9d6c2ea-4fd0-44cc-9932-ae2c7cd0f6ac` for lifecycle testing. Blank create remained
disabled. The inclusive date range passed and the reversed range was rejected by the
client-side date-order guard. Remaining lifecycle, task-review, conversation,
evidence, and observability checks are still open. See the
[creation results](../ui/interaction-test-results-2026-12-13.md#mt-05-continuation--concern-creation-and-duplicate-review).

### MT-05 checkpoint — task review and resolution

The concern patch, start/Open transitions, follow-up task creation, and resolution
passed. Completing the linked task in a second tab while the resolution form remained
open triggered the expected `task_review_required` feedback. The review showed zero
open tasks, retained the resolution summary, and reset the confirmation checkbox;
reconfirming allowed resolution. The concern is Resolved and its synthetic task is
Completed. Dismissal/correction, linked conversation, evidence, observability, and
cleanup remain open. See the
[task-review results](../ui/interaction-test-results-2026-12-13.md#mt-05-continuation--patch-status-transitions-follow-up-task-and-task-review-concurrency).

### MT-05 checkpoint — dismissal and correction lineage

The closed-to-open confirmation/reason flow and dismissal gate passed. Correcting
the dismissed concern produced successor `1d476c9c-788a-4205-88fe-90d6e4400377`
with the original record preserved as its dismissed predecessor. The replacement
context table showed the Birch Townhome/Morgan Chen lease context changing to
Spruce House/Sam Rivera General rental. The new subject triggered duplicate review
again, and the independent-record reason was required. Conversation link/unlink,
evidence, console/network observability, and cleanup remain open. See the
[correction results](../ui/interaction-test-results-2026-12-13.md#mt-05-continuation--reopen-dismissal-and-corrected-successor).

### MT-05 checkpoint — conversation links

The concern-linked conversation record, existing property-scoped conversation link,
and reason-gated unlink all passed. The picker limits candidates to conversations
matching the concern's property; a UTC-only standalone record was correctly excluded.
Adding a different-time-zone property to that conversation was blocked by the
time-zone consistency rule, so I discarded that correction draft and used a
property-scoped synthetic candidate. Empty conversation validation exposed a
confirmed defect: the required Message / notes error reads `Choose or enter .`.
The prioritized fix is Slice 3.3. Concern evidence, network status, and cleanup remain
open. See the
[conversation results](../ui/interaction-test-results-2026-12-13.md#mt-05-continuation--conversation-link-and-unlink).

### MT-05 checkpoint — evidence upload gate

The concern evidence route and required-file form loaded. Chrome blocked selection
of the synthetic fixture because the extension lacks file-URL access; no upload or
archive occurred and no record changed. The browser permission was left unchanged.
Evidence success/archive, full HTTP status collection, and cleanup remain open. See
the [upload result](../ui/interaction-test-results-2026-12-13.md#mt-05-continuation--concern-evidence-upload-gate).

## Checkpoint — 2026-12-13 — PR-01 provider directory filters

Search, preference/category, archive state, category assignment, exact service and
service-area labels, and reference-presence filters were exercised. There were 22
active providers, so pagination controls did not render. The expanded panel has no
`propertyId` selector although the plan specifies one; follow-up is Slice 3.4. No
provider records changed, and the console error log was empty. Provider create/edit,
child records, and catalog workflows remain open. See the
[PR-01 report](../ui/interaction-test-results-2026-12-13.md#pr-01--provider-directory-filters-and-pagination).

## Checkpoint — 2026-12-13 — PR-02/PR-03 provider profiles and child records

Reused a synthetic Owner identity for the Business provider role, tested the Avoid
reason, and verified official-ID masking and reveal/hide. Created a category
assignment, service, service area, reference, reputation link, and property work
history; edited and archived/restored the service. The reference's mailto/tel links
and reputation link's new-tab label were present. Profile edit remains inconclusive:
the submit action saved an unfinished form, and the leave prompt did not close on
Save and leave before the draft was discarded. Service-area, reference, and work
history each required a second primary-action click after an unfinished-form-saved
state. Re-test these flows to distinguish expected recovery behavior from a submit
failure. Individual provider, duplicate review, contact management, provider archive
and role restore, remaining child lifecycles, catalog, engagement/work-journal
subcomponents, final cleanup, and console/network sampling remain open. See the
[PR-02/PR-03 results](../ui/interaction-test-results-2026-12-13.md#pr-02pr-03--provider-profile-and-child-records-partial).

## Checkpoint — 2026-12-13 — Provider lifecycle and category catalog

PR-02 exercised Individual/Business creation, duplicate name/contact confirmation,
Avoid reasons, ID masking, profile edit, shared contact create/edit/archive/restore,
provider archive/restore and the contact-first guard. Provider-origin task and
conversation links preserved the party context. A no-change **Save and close** created
an unfinished provider draft, which was discarded; the separate **Save and leave**
prompt after editing Notes remains unresolved. PR-03 completed category assignment,
all five child record lifecycles, provider History snapshots, and populated Beacon
Electric Maintenance jobs showing current and superseded entries with issue links.
Current Maintenance assignments rendered their empty state. PR-04 category History
showed create, update, archive, and restore snapshots including the reason and cleared
archive fields. Recovery returned to `0 forms`. Synthetic provider roles, child
records, one task, one conversation, and one catalog category remain pending cleanup.
See the [provider results](../ui/interaction-test-results-2026-12-13.md#pr-02pr-03pr-04-continuation--provider-lifecycle-and-catalog).

## Checkpoint — 2026-12-13 — Settings preferences and hosted gates

S-01 verified appearance and Home-refresh persistence across reload/second tab, then
restored the observed system-theme and five-minute-refresh baseline. A stale preference
save in a second tab was safely blocked while preserving its draft; `Load current
preferences` was exercised. S-02 hid Providers, moved Properties below Owners, verified
the hidden destination under `More`, and restored defaults. S-03/S-04 showed the expected
Free-pilot AI-disabled messages. S-05 storage refresh rendered Protected status and
28% usage after synthetic fixtures had accumulated. The recovery-details unavailable
state reproduced on refresh; self-service recovery and `503` restore controls were not
present. G-05 passed drawer open/close, route auto-close, desktop More, and all tested
routes at 390 px. At 320 px, `/maintenance` overflowed by 29 px due to the `Cancelled`
status label; Slice 3.5 tracks remediation. Unknown-outcome retry, browser console
beyond inspected Settings/AI pages, network status, remaining route cases, and synthetic
cleanup remain open. See the [responsive results](../ui/interaction-test-results-2026-12-13.md#g-05--responsive-navigation-and-horizontal-overflow) and
[Settings results](../ui/interaction-test-results-2026-12-13.md#s-01s-02--appearance-refresh-navigation-and-preference-conflict).

## Checkpoint — 2026-12-13 — Search return and responsive layouts

G-02 now includes `⌘+K` from Settings, `← Back to Home`, and browser Back/Forward;
all returned to the expected route and focus state. G-05's mobile drawer opened and
auto-closed after navigation. The top-level pages fit at 390 px; at 320 px,
`/maintenance` expanded to 349 px because its `Cancelled` status label extended beyond
the viewport. Desktop `More` exposed the hidden Providers link and defaults were
restored. Slice 3.5 tracks the responsive defect. No browser console errors were
captured. See [G-02](../ui/interaction-test-results-2026-12-13.md#g-02--keyboard-shortcut-short-query-prompt-and-grouped-search) and
[G-05](../ui/interaction-test-results-2026-12-13.md#g-05--responsive-navigation-and-horizontal-overflow).

## Checkpoint — 2026-12-13 — Search groups and responsive overflow menu

G-02 now passes: the broad `er` query rendered all eight groups; all five groups
with more than 10 matches paginated and returned to the first page, and smaller
groups had no next-page control. The archived toggle and cursor/query URL state
were verified; search/Home console error and warning logs were empty. HTTP status
inspection remains unavailable. G-05's desktop overflow check now also passes at
1200 px: hiding Maintenance placed it in the `More` menu, then Restore defaults
and Save returned navigation to baseline. The existing 320 px Maintenance
overflow defect remains open. The 375 px viewport had no horizontal overflow,
and its navigation drawer opened, closed, and auto-closed after navigation.
See [G-02](../ui/interaction-test-results-2026-12-13.md#g-02--keyboard-shortcut-short-query-prompt-and-grouped-search) and
[G-05](../ui/interaction-test-results-2026-12-13.md#g-05--responsive-navigation-and-horizontal-overflow).

## Checkpoint — 2026-12-13 — Recovery-list cleanup and shell links

G-01 read-only inspection confirmed the populated feedback and invite links open in a
new tab with `noopener noreferrer`; the external forms were not opened, and null-link
configuration remains unavailable. G-03 Recovery-list discard removed the stale Create
provider draft (six forms to five) after the native confirmation; existing records were
untouched. Back/Forward between Recovery and Settings passed. Five saved forms remain
for dependent cases/final cleanup. See [G-01](../ui/interaction-test-results-2026-12-13.md#g-01--landing-branding-and-sidebar-footer) and
[G-03](../ui/interaction-test-results-2026-12-13.md#g-03--auto-save-and-unfinished-form-recovery).

## Checkpoint — 2026-12-13 — Two-tab workflow revision conflict

P2-CF-01 and G-08 stale-revision handling passed with the existing synthetic provider
task. The second tab's stale edit was paused and retained; `Review current task` showed
the latest Notes value, and `Keep my edits with this reviewed revision` allowed an
explicit save. G-08's outcome-unknown View, Check, Retry, Fix and continue, and Discard
paths were also exercised on disposable import drafts. Confirmed Discard reconciled the
attempt, cleared the saved form, and left retained-source count unchanged at five; no
console errors or warnings were logged. The synthetic task remains for final cleanup.
See the [conflict result](../ui/interaction-test-results-2026-12-13.md#p2-cf-01--two-tab-task-revision-conflict) and [G-08 results](../ui/interaction-test-results-2026-12-13.md#g-08--generic-command-stale-revision-and-outcome-unknown-engine).

## Checkpoint — 2026-12-13 — Conversation lifecycle and filters

P2-TK-04 covered property/participant/date/direction/channel/status/linked-task filters,
owner-concern scoped directory navigation, draft edit/discard, record and correction
lineage, preservation of the original recorded timestamp, follow-up task creation, and
the inbound owner-concern handoff. The empty conversation form again produced the
unlabeled `Choose or enter .` Message / notes error, tracked by Slice 3.3. No real
message was sent. The test conversation predecessor/successor, open follow-up task and
owner concern remain for final cleanup. See [P2-TK-04 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-04--conversation-lifecycle-filters-and-owner-handoff).

## Checkpoint — 2026-12-13 — Retained-source admission

P2-TK-05 admitted one synthetic Email message with a `.invalid` participant and
synthetic origin identifiers. The saved source detail showed Ready evidence,
Unprocessed attention status, Comparison available, and zero attachments. Empty
admission reproduced the same unlabeled required-message validation text as
conversation recording; Slice 3.3 covers the shared labeling issue. Filters,
source lifecycle, correction/supersession, and conversation conversion remain open.
Synthetic source `366d7f9d-9c2e-48b5-86c5-ac5f963e6a81` remains for those tests and
final cleanup. See [P2-TK-05 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-05--retained-source-admission).

## Checkpoint — 2026-12-13 — Retained-source filter sampling

P2-TK-05's source detail and filter subcomponents are partially covered. Imported
evidence, original timing/references, audited revision read, Admit operation history,
and the empty duplicate-candidate state rendered as expected. Sampled kind/channel,
review, technical, identity, duplicate, origin and received-time filters synchronized
to query state; available synthetic record matched the positive branches, while other
review/technical/identity/duplicate values returned the empty state. Remaining
source-kind/channel enum values were subsequently checked and returned empty states as
expected. An inverted received-time range produced inline start-before-end validation
and left the URL/list unchanged. No data changed during filtering. See [filter results](../ui/interaction-test-results-2026-12-13.md#p2-tk-05--retained-source-directory-filter-sampling).

## Checkpoint — 2026-12-13 — Retained-source lifecycle

P2-TK-05 exercised Mark processed, source correction with reason and revision history,
supersession and reciprocal replacement links, dismissal/reopen with required-reason
validation, and recording a synthetic conversation from the replacement source. The
linked conversation detail retained its source relation and stated that nothing was
sent. No console errors were captured. File import/limits and cleanup remain open.
Sources `366d7f9d-9c2e-48b5-86c5-ac5f963e6a81` and
`75737103-04ef-46d0-a821-753afd8e2d49`, plus conversation
`cfa14dbb-f006-4870-bb5f-fa77dbcce717`, remain synthetic pending supported cleanup.
See the [lifecycle results](../ui/interaction-test-results-2026-12-13.md#p2-tk-05--retained-source-lifecycle-and-conversation-linkage).

## Checkpoint — 2026-12-13 — File-import constraints and recovery

P2-TK-05's chooser now works through the documented filechooser API. Exactly 20 small
files and exactly 100 MiB were accepted; 21 files, 50 MiB + 1 byte, 100 MiB + 1 byte,
long names, `#`, `%`, and zero-byte files were rejected. Source attachment and Raw
source roles both appeared and saved correctly. A valid single-file source and a
two-file source resumed from Recovery and were dismissed. A reversed two-file manifest
unexpectedly entered Submission needs checking; Check and Retry stayed unknown until
confirmed **Fix and continue**, after which the original-order manifest saved once.
Added Slice 3.9 for this incorrect unknown-outcome handling. The no-file import still
saves zero attachments (Slice 3.6). See the [import results](../ui/interaction-test-results-2026-12-13.md#p2-tk-05--file-import-empty-selection-and-chooser-limit).

## Checkpoint — 2026-12-13 — Lease file upload

P2-FL-01 passed zero-byte, >50 MiB, and unsafe-length filename checks on a synthetic
lease upload form. A 35-byte `one.txt` saved as a Supporting document; lease detail
showed its download link and expandable metadata/history. No archive control was
rendered in the Lease documents section. Inspection, expense, deposit deduction,
maintenance issue, generic upload recovery/hash, archive and download-integrity cases
remain open. The synthetic attachment remains linked to lease
`d8cf3863-f893-427d-aa56-ec739e3cde0d` pending dependent checks and final cleanup. See
the [P2-FL-01 results](../ui/interaction-test-results-2026-12-13.md#p2-fl-01--file-upload-validation-and-lease-evidence).

## Checkpoint — 2026-12-13 — Home live-update hold

H-02 passed. Home Refresh disabled while loading. Creating a synthetic urgent task
from a second tab changed the Needs action count from 52 to 53, while Home preserved
the prior capture and showed `New items need attention`; selecting **Show updated
list** released the hold. The new `[UI-TEST]` task appeared in the full Needs action
collection. No console errors were captured. Task `f5654317-b2f9-4368-ac15-915d838d3b49`
remains pending cleanup. See [H-02 results](../ui/interaction-test-results-2026-12-13.md#h-02--manual-refresh-and-live-update-hold).

## Checkpoint — 2026-12-13 — Home concern follow-up link

H-03's conditional link passed for a task created through the dedicated
`owner_concern.follow_up` workflow. A mismatch remains: a generic Open task related to
the same concern appears in the concern's **Follow-up tasks** section, but the Home
concern row does not link to it when the dedicated task is completed. Added Slice 3.7
to define consistent Home linking and coverage for multiple Open children. The
dedicated synthetic task `bc60a314-e7dd-4b47-94e8-c91e4698898c` is Completed with a
synthetic outcome; generic task `e03d44fa-8d37-4a24-9764-9a45e923d97f` remains Open.
Both and the synthetic concern remain pending supported cleanup. See [H-03 results](../ui/interaction-test-results-2026-12-13.md#h-03--work-queue-sub-tabs-and-keyboard-navigation).

## Checkpoint — 2026-12-13 — Task deadline filters

P2-TK-01's overdue, today, next-seven-days and no-due-date filters each synchronized
to the matching `due` query parameter and returned 2, 3, 4 and 2 tasks respectively.
Clearing the filter restored `/tasks`. This completes the task deadline-period filter
branches; the distinct follow-up Due state under P2-TK-02 remains open. See [P2-TK-01 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-01--task-directory-lifecycle-timed-deadline-and-dst-validation).

## Checkpoint — 2026-12-13 — Follow-up state filters

P2-TK-02's follow-up directory mode and `state` URL values were exercised. The
Unscheduled filter returned the waiting task after removing its follow-up date; the
task's prior timestamp and UTC zone were restored through the supported reschedule
form. Scheduled and overdue states were also observed. Due returned no results, and
the server's exact-instant equality rule makes that state impractical to capture in a
live browser. Added Slice 3.8 to define a stable due window and a deterministic clock
test seam. See [P2-TK-02 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-02--waiting-context-and-home-synchronization).

## Checkpoint — 2026-12-13 — Non-UTC task reminder

P2-TK-03's property-timezone branch passed with disposable task
`aa55ca54-c34c-40c6-be9e-8d28aa8f67b0` linked to Spruce House. Its reminder form and
detail both displayed America/New_York; the reminder was dismissed and the test task
was deleted through the UI. No synthetic record remains from this branch. See
[P2-TK-03 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-03--task-reminders).

## Checkpoint — 2026-12-13 — Task reminder status filters and delete gate

P2-TK-03 rechecked on existing synthetic task `23b33a31-2f31-42b3-a845-6709d06a3e8a`:
reminder creation, Scheduled and due / History / All views, URL anchor, browser
timezone, acknowledge, and dismiss passed. An acknowledged reminder kept Delete
hidden; once every reminder was dismissed on isolated task
`5f1ce93a-783a-49d8-9ea4-704d81f7eb9a`, Delete became available and was not
activated. The isolated task was canceled with a reason and its reminder history
retained. Recovery showed `0 forms`. No failure reproduced; endpoint status and
console logs were not available through this UI surface. See [P2-TK-03 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-03--task-reminders).

## Checkpoint — 2026-12-13 — Property Add task entry points

P-03's Overview and Maintenance **Add task** links both opened a property-prefilled
task form. Empty submission named the required Title and preserved the property
context; the Overview path created a synthetic task, showed its property relation and
property-list entry, then deleted it through the task workflow. The second empty form
was discarded and did not add a Recovery draft. Successful lease save and property
Conversation filters remain open. The property Conversations tab showed four records and
Record conversation, but no filters; shared directory filters are covered in P2-TK-04.
This is a plan-to-UI gap, not a confirmed defect. See [P-03 results](../ui/interaction-test-results-2026-12-13.md#p-03--property-workspace-sub-tabs).

## Checkpoint — 2026-12-13 — Conversation directory filters

P2-TK-04 now covers the shared directory's property and participant scopes, follow-up
state options, current/draft/correction/discarded views, every direction and channel,
Dec 13/14 boundaries, an inclusive two-day range, reversed-range validation, and
filter reset. The direct property scope banner and Show all action passed. The
property's own Conversations tab has no filters, so that is recorded as a plan-to-UI
gap. No console errors were captured; HTTP request status remains unavailable. See
[P2-TK-04 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-04--conversation-lifecycle-filters-and-owner-handoff).

## Checkpoint — 2026-12-13 — P2-FL evidence upload and archive

The current file chooser API selected synthetic files successfully without changing
Chrome permissions. Lease, expense, inspection-observation, deposit-deduction, and
maintenance uploads passed their exercised size/name checks. Inspection, deposit,
and maintenance evidence association archive and return links passed. Lease upload
saved an Available supporting document. Recovery blocked `small-01.txt` and accepted
the exact original `one.txt`; the resulting inspection association was archived. An
expense evidence download saved to `/private/tmp`; its 35-byte content matched the
source SHA-256 exactly. Direct content navigation and shell `curl` could not report
an HTTP status, so endpoint/5xx observability remains open. Lease and expense
evidence associations remain attached to synthetic fixtures. The test deposit
deduction was deleted, leaving its pre-existing settlement draft unchanged.
See [P2-FL-01 results](../ui/interaction-test-results-2026-12-13.md#p2-fl-01--file-upload-validation-and-lease-evidence).

## Checkpoint — 2026-12-13 — M-08 owner-report evidence

Uploaded a 35-byte synthetic file to pending owner report
`21b89411-6097-45da-b6c0-03fe8a5c81c9`, confirmed it appeared in Supporting
evidence, and archived the association afterward. The verification UI exposed both
receipt modes; the existing-receipt selector had no candidates. The new-receipt
form required a rent allocation, but this report references the seeded Spruce House
lease, so no receipt was submitted. The report remains Pending, with the test file
retained only in archived history. Recovery later showed no saved verification
form. The final cleanup discarded all five remaining test drafts and confirmed
`0 forms`. See [M-08 results](../ui/interaction-test-results-2026-12-13.md#m-08--owner-reported-rent-and-verification-modes).

## Checkpoint — 2026-12-13 — Inspection handoffs and Recovery cleanup

From finalized inspection `20ab917b-4116-4726-b290-57ae4f7ecec0`, the maintenance
issue form prefilled Cedar Cottage / Whole home and the observation-based summary.
The task form prefills the observation title; a test task saved with the correct
`condition_observation` relation, linked back to the observation detail, and was
deleted. The deposit-settlement link opened the associated completed settlement.
Print invocation rendered two pages, with a blank second page; Slice 3.10 tracks the
fix. No maintenance issue or seeded financial record was created. Recovery cleanup
displayed `0 forms`. See the [L-08 results](../ui/interaction-test-results-2026-12-13.md#l-08--inspection-walkthrough-observation-correction-and-finalization).

## Checkpoint — 2026-12-13 — Global links, inventory return and move-out review

Opened both configured footer links in separate tabs; the feedback and invite forms
rendered, no fields were entered, and neither form was submitted. H-07 now verifies
all four inventory modes, scoped opening, restart, rental-unit deep links, **Return
Home**, and **Back to Properties**. Pagination controls were absent at the available
result counts. P-05 found and exercised an ended synthetic lease, including its
recorded-move-out section, correction form gates, and final-rent route. L-07 opened
the post-move-out inspection form, verified its pinned report kind and required
operator field, then discarded it. Recovery remained at `0 forms`.

The final error/warning console query returned no entries across 17 open local app
tabs. HTTP response statuses remain unavailable in this browser surface. The report
still has partial and blocked cases and pending synthetic-data cleanup; continue with
the next untested, safely exercisable branch. See the [results report](../ui/interaction-test-results-2026-12-13.md#full-test-coverage-matrix).

## Checkpoint — 2026-12-13 — Occupied-suite archive blockers

P-04 follow-up verified Archive suite is disabled for both occupied synthetic
suites. Each readiness page listed the signed-lease and occupied-space blockers
and linked the matching lease. P-07 property archival also showed the open owner
concern and both occupied suites with direct links, with Archive property
disabled. All temporary archive forms were discarded after review; no official
record changed. Reproduction steps and expected/actual results are in the
linked findings report. Continue with remaining runnable matrix branches and
final synthetic-data cleanup; the full interaction plan is not complete.

## Checkpoint — 2026-12-13 — Home collection cursor expiration

H-04 page-2 continuation was invalidated by creating a temporary `[UI-TEST]`
task in a second local app tab. The collection showed its expired/changed-cursor
message. Refresh preserved the horizon/date/page-size filters, returned to page
1, and pagination resumed. The temporary task was canceled and remains only in
task history; Recovery showed 0 unfinished forms. Both tested tabs had no
console errors or warnings. Other collection refresh failures and the remaining
test-plan branches are still open. See [H-04 results](../ui/interaction-test-results-2026-12-13.md#h-04--home-collections).

## Checkpoint — 2026-12-13 — Inventory pagination recheck

H-07 Vacant inventory was rechecked after the property lifecycle tests. It showed
7 vacant units, including the synthetic suite, and rendered no page-size or Next
control. No record changed during this check, and the current tab had no console
errors or warnings. Pagination remains unavailable at the rendered count. See
[H-07 results](../ui/interaction-test-results-2026-12-13.md#h-07--home-inventory-sub-views).

## Checkpoint — 2026-12-13 — Property lease draft save

P-03 successfully created a commercial month-to-month draft for the synthetic
property/suite and existing synthetic tenant, verified its terms on the saved
result and lease detail, then voided it before signature. The void remains in
history; occupancy did not change and Recovery returned to `0 forms`. The test
plan now points to `/leasing` for the global directory and `/properties/:id/leases`
for the property sub-tab; `/leases` is not a directory route. See [P-03 results](../ui/interaction-test-results-2026-12-13.md#p-03--property-workspace-sub-tabs).

## Checkpoint — 2026-12-13 — Money report stale-source recovery

M-10 reopened a captured Operating receipts URL after its `sourceRevision` had
become stale. The UI identified changed underlying records without showing zero
totals; **Restart reporting with these filters** retained the period/property
scope, removed the stale revision, and loaded 13 records totaling USD 25,405.01.
No financial data changed in this check. Console errors/warnings were empty; the
HTTP status was not observable. The owner filter remains absent from the report
controls. See [M-10 results](../ui/interaction-test-results-2026-12-13.md#m-10--reports-filters-and-drill-downs).

## Checkpoint — 2026-12-13 — Expense category restore

M-09 restored `[UI-TEST] Expense category` (`88885ffc-3561-4688-8b69-ec90ad3bc99e`)
through the normal workflow after confirming the action and entering a reason. The
completion view and detail confirmed Active status with one linked expense; the
linked expense remains voided. Recovery showed `0 forms`, and no browser-console
errors or warnings were captured. See [M-09 results](../ui/interaction-test-results-2026-12-13.md#m-09--expense-category-lifecycle).

## Checkpoint — 2026-12-13 — Expense evidence upload and archive

M-04 uploaded `one.txt` to synthetic expense `53d4ec62-2d8f-4f69-ba2b-5fd1c5dc403d`
through the supported browser file-chooser API. The UI displayed the filename, MIME
type, size, and SHA-256 before save. The new evidence association was archived with a
reason; its history and file metadata remained visible, while the older active
association stayed intact. Recovery showed `0 forms`; console errors/warnings were
empty. This clears the earlier chooser blocker for this branch. See [M-04 results](../ui/interaction-test-results-2026-12-13.md#m-04--expense-creation-refunds-voids-and-expense-filters).

## Checkpoint — 2026-12-13 — Expense filters and pagination

M-04 category, payer-kind, named-payer, date-range, inclusive same-day boundary,
empty-result, clear-filter, and Next/First result-page checks passed. The URL
reflected `categoryId`, `paidByKind`, `paidByPartyId`, date bounds, and the
continuation cursor; Clear filters removed them. The plan's space and lease-scope
filters were not rendered. No records changed, and the directory was left reset.
Console errors/warnings were empty; HTTP status was not observable. See [M-04
results](../ui/interaction-test-results-2026-12-13.md#m-04--expense-creation-refunds-voids-and-expense-filters).

## Checkpoint — 2026-12-13 — G-03 recovery discard completion

Retested Recovery-list **Discard** using a fresh `[UI-TEST]` task draft. The
confirmation was accepted and `/settings/recovery` returned to `0 forms`. The
earlier resumed-form discard, restored values, no-prompt navigation, and browser
Back/Forward checks are recorded in the results report. G-03 is now fully covered;
the native confirmation delay was a browser automation constraint, not an app
failure. No official task record was created. See [G-03 results](../ui/interaction-test-results-2026-12-13.md#g-03--auto-save-and-unfinished-form-recovery).

## Checkpoint — 2026-12-13 — Task follow-up filters and related scope

P2-TK-01 exercised `All`, `Scheduled`, `Due`, `Overdue`, and `Unscheduled` at
`/tasks?followUps=true`; counts were 1, 0, 0, 1, and 0. The property filter for
`[UI-TEST] Property Creation` returned two matching tasks and clearing it restored
the full directory. Earlier P2-TK-02 coverage confirmed the positive Unscheduled
state. The positive Due state remains time-bound by exact `follow_up_at_utc == now`;
test cleanup remains pending. See [P2-TK-01 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-01--task-directory-lifecycle-timed-deadline-and-dst-validation).

## Checkpoint — 2026-12-13 — Tenant archive controls and conversation correction

T-03 confirmed archived synthetic tenant `[UI-TEST] Taylor Lane` retained shared
identity/contact controls, hid tenant preferences and official-ID edit actions, and
restored cleanly to Active. Its contact-edit draft was discarded. A tenant-linked
conversation correction created a superseding version with the original occurrence
time preserved and the earlier follow-up task linked from history. No message was
sent. Removing a contact referenced by tenant preferences reproduced a recovery-
payload mismatch twice and is tracked in Slice 3.11. The blocked form was
discarded, Recovery returned to 0 forms, and the original preferred email was
restored as Primary. The normal contact-edit form was also saved, resumed,
committed, and restored to its original label; Recovery returned to 0 forms. Only
final synthetic cleanup and the blocked preferred-contact replacement remain.
See [T-03 results](../ui/interaction-test-results-2026-12-13.md#t-03--contact-removal-and-restoration-follow-up).

## Checkpoint — 2026-12-13 — M-01 scoped money-tab query hygiene

M-01 switched between Money tabs with property, owner, and lease context. Each
scope ID remained in the destination URL, while Rent-only status/timing filters
were removed. Categories confirmed the property scope, owner reports retained the
owner ID, and lease Expenses/Deposits/Reports retained the lease ID. Selecting
Payment timing Late also reset the incompatible Due status filter. The Jan 1–31,
2027 date range returned exactly the matching USD 1,900 rent period. A synthetic
USD 1,950 receipt was split between the January rent period and USD 50 tenant
credit; applying the credit to February passed, then voiding the test receipt
restored both rent balances. A no-new-charges sync preview was confirmed and
completed without adding duplicate periods. Recovery shows `0 forms`. The lease
summary still identifies Dec 22 as uncovered while the preview lists active
future periods; Slice 3.12 tracks review of that wording/scope. Unique-reference
payment lookup, remaining interaction cases, and final synthetic cleanup remain
open: **Find a payment** has no reference input, so amount/date searches passed but
reference lookup is tracked in Slice 3.13. See
[M-01 results](../ui/interaction-test-results-2026-12-13.md#m-01--rent-groups-filters-payment-lookup-and-lease-context).

## Checkpoint — 2026-12-13 — M-08 synthetic owner relation

Rechecked report creation against an explicit synthetic owner/lease pair. The UI
selected `[UI-TEST] Owner` on `[UI-TEST] Property Creation`; the submitted report
failed with “Complete a valid owning financial command.” The directory confirmed no
report was created, the synthetic rent balance was unchanged, and Recovery returned
to `0 forms`. Payment-method switching retained the masked reference and cleared the
Other-method note as specified. The create failure blocks successful verification,
receipt creation/adoption, duplicate conflict, and correction creation. Details and
reproduction steps are in the
[M-08 results](../ui/interaction-test-results-2026-12-13.md#m-08--owner-reported-rent-and-verification-modes).

## Checkpoint — 2026-12-13 — Completed UI branches and status audit

H-04 collection routes, filters, pagination, and stale-cursor recovery are complete;
the plan does not specify a separate generic refresh-error branch. H-05, P-02,
MT-03, and MT-04 also have all requested UI branches exercised, so they are marked
PASS; console/HTTP observability gaps remain documented separately. P-05, P-06,
O-02, O-03, and T-04 passed and were removed from the incomplete list because their
remaining work is synthetic-data cleanup only. Search pagination (G-02) is complete.
The 320 px Maintenance overflow remains a confirmed G-05 defect. Outstanding test
branches, environment-blocked gates, and global synthetic-record cleanup remain in
the current list and the results report.

## Checkpoint — 2026-12-13 — Outcome-unknown discard and recovery cleanup verified

Accepted the native confirmation for the saved `[UI-TEST]` inspection-create preview and
discarded the empty Import file draft. At 10:32 PM America/Los_Angeles, `/settings/recovery`
showed `0 forms`, with **Check submissions** and **Continue editing** empty. Then a new
disposable import draft was resubmitted with its two fixture files in the wrong order,
reaching **Submission needs checking**. Confirming **Discard changes** triggered
reconciliation, returned to Recovery with `0 forms`, and left the retained-source count
at five. No official record was created; console errors/warnings were empty. This covers
G-08's remaining recovery path; G-08 is complete. P2-TK-05 still fails for the separately
documented import defects. See [G-08 results](../ui/interaction-test-results-2026-12-13.md#g-08--generic-command-stale-revision-and-outcome-unknown-engine),
[P2-TK-05 results](../ui/interaction-test-results-2026-12-13.md#p2-tk-05--retained-source-admission), and [L-09 results](../ui/interaction-test-results-2026-12-13.md#l-09--inspection-template-crud-and-filters).

## Checkpoint — 2026-12-13 — H-06 waived-fee Home totals

On synthetic assessment `e632b22e-6735-4583-a1da-94a4b4dbb277`, recorded a full
USD 13.34 waiver with a `[UI-TEST]` reason. Home refreshed to USD 200.00 overdue rent,
USD 0.00 unpaid fees, and USD 200.00 total due; its waived-fee review link disappeared.
Recovery remained at `0 forms`, and browser console errors/warnings were empty. H-06
remains partial because no rent period has multiple fee assessments to expose the
conditional **View all N late fees** link. The synthetic waiver remains in audit history.
See [H-06 results](../ui/interaction-test-results-2026-12-13.md#h-06--home-late-fee-totals-and-partial-payment).

## Checkpoint — 2026-12-13 — T-03 contact removal and restore repeat

Removed and restored Jordan Avery's synthetic secondary email through the tenant
contact workflows. Removal required its confirmation checkbox and retained the
archived contact; restore returned it to Active and nonprimary. Recovery showed
`0 forms`, and browser console errors/warnings were empty. To prepare the separate
preferred-reference case, the secondary email was then promoted to Primary and set
as the Preferred contact. The Remove form's **Add resolve contact references entry**
was opened, but its blank entry was discarded without submitting; the previously
reproduced recovery-payload defect remains the result for that branch. Restored
`ui-test-tenant@example.invalid` as both Primary and Preferred; the secondary email
remains Active and nonprimary. Recovery showed `0 forms` at 10:58 PM. See [T-03
results](../ui/interaction-test-results-2026-12-13.md#t-03--contact-removal-and-restoration-follow-up).

## Checkpoint — 2026-12-13 — M-06 stale financial review

Added a `[UI-TEST]` USD 1.00 credit in a second tab while the synthetic deposit
settlement approval review was open. **Refresh approval review** displayed the
source change and recalculated the proposal from USD 2,150.00 to USD 2,151.00;
**Use latest proposal** loaded the current amounts. The confirmation remained
unchecked, approval stayed disabled, and no approval was submitted. Deleted the
temporary credit and discarded the saved approval form; `/settings/recovery`
showed `0 forms`, and the settlement returned to USD 0.00 credits / USD 2,150.00
proposed refund. Console errors and warnings were empty. The stale-review branch
is complete; file/inspection/expense evidence, archive, print, and older synthetic
settlement cleanup remain open. See the [M-06 results](../ui/interaction-test-results-2026-12-13.md#m-06--deposit-settlement-lifecycle-interest-noticedispute-and-statement).

## Checkpoint — 2026-12-13 — M-06 statement print preview

Opened the native Chrome print interface for the completed replacement settlement
after the browser automation click timed out. The rendered print document has four
pages; pages 3–4 contain only print headers and footers. Canceled without saving a
PDF and left the settlement unchanged. The print defect is tracked in [Slice
3.15](#slice-315--p2-remove-trailing-blank-deposit-statement-pages). File, inspection,
and expense evidence sources, archive, and settlement test-record cleanup remain
open. See the [M-06 results](../ui/interaction-test-results-2026-12-13.md#m-06--deposit-settlement-lifecycle-interest-noticedispute-and-statement).
