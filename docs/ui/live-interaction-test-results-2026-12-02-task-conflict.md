# Demo A task conflict and checklist verification

**Date** 2026-12-02 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Prior results](live-interaction-test-results-2026-12-02-expense-seed.md) · [Checklist](interaction-test-plan.md) · [Remediation](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Release and qualification

Deployed the qualified image `sha256:950258579a61cfefd0b7ed96ccb8781556a7560ff9f446da70b6ee23fb63f356` to Demo A after verifying off-host point `cbf326c1-5623-47fa-9556-702976f61cb4`.
The release tag is `pilot0-20261202-20f97379-task-conflict-r2`. The archive hash is `424e41fcd8cd682d17a30daca75357d7186e7d67cda35f1e35d626afba69dff1`.
The staged image completed two isolated seed runs with 219 journal entries and two evidence files each. The existing Demo A workspace and seed were retained.

Both focused browser regressions and 122 backend recovery tests passed. The release workspace passed frontend lint, format and type checks before concurrent edits. Later whole-workspace lint and type checking reported diagnostics in the in-progress Inspections changes outside the deployed release. Ruff format passed. Ruff still reports eight baseline findings in the Operator service. The workspace extracts the source conflict check into a helper with the same behavior as the deployed inline checks.

## Live smoke checks

**5 passed, 0 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Passed |
| SMOKE-02 | Home dashboard, search and multi-source overview read parity | Passed |
| SMOKE-03 | Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Passed |
| SMOKE-04 | Financial ledger, reporting parity and logical storage accounting | Passed |
| SMOKE-05 | Maintenance issue, appointment scheduling, Home calendar and finish flow | Passed |

The first candidate passed all five canaries. Its hosted UI run passed 56 tests and exposed four Maintenance assertions that assumed one page and no resolved history. The final UI run uses the same seeded issue assertions across the displayed pages and filters the empty-state case to an explicit unused date range.

## Full live UI suite

**60 passed, 0 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| 1 | home page shows the day heading, work queue tabs and actions | Passed |
| 2 | day heading summarizes items needing action | Passed |
| 3 | work queue tabs switch panels | Passed |
| 4 | filters button discloses the home filter form | Passed |
| 5 | side collections link to full collection views | Passed |
| 6 | inventory summary links vacant and unknown occupancy | Passed |
| 7 | recorded money shows metrics and the money period | Passed |
| 8 | leasing directory lists the seeded signed leases | Passed |
| 9 | lease status filter narrows the directory | Passed |
| 10 | maple house lease shows terms and participants | Passed |
| 11 | office lease cards read commercial | Passed |
| 12 | lease detail links to its money records | Passed |
| 13 | back to leasing returns to the directory | Passed |
| 14 | create lease draft opens the lease workflow | Passed |
| 15 | birch townhome lease detail shows its late-fee policy and paid assessment | Passed |
| 16 | maintenance directory lists the seeded active demo issues | Passed |
| 17 | issue cards show status, priority, category and property | Passed |
| 18 | category and priority filters narrow the issue list | Passed |
| 19 | status filter shows the empty state when nothing matches | Passed |
| 20 | opening an issue shows its quotes and returns to maintenance | Passed |
| 21 | owner concerns tab lists seeded concerns and filters to an empty state | Passed |
| 22 | report issue opens the maintenance create workflow | Passed |
| 23 | money workspace shows its views and rent filters | Passed |
| 24 | rent tab lists the seeded expectations | Passed |
| 25 | payment status filter separates paid, partial, and unpaid rent | Passed |
| 26 | birch townhome shows its rent expectations including unpaid current month | Passed |
| 27 | willow house prepayment is a paid future expectation | Passed |
| 28 | expenses tab lists the seeded paid expenses | Passed |
| 29 | deposits tab lists the funded security deposits | Passed |
| 30 | scheduled checks tab lists seeded checks across lifecycle states | Passed |
| 31 | owner reports tab lists pending, verified, and rejected reports | Passed |
| 32 | late fees tab lists paid and unpaid assessments and filters by payment status | Passed |
| 33 | reporting tab shows late fees received from seeded payments | Passed |
| 34 | owners directory lists the seeded client owners | Passed |
| 35 | owner search filters by name | Passed |
| 36 | owner cards show related property counts and bounded previews | Passed |
| 37 | archived filter shows the empty directory state | Passed |
| 38 | ownership status filter keeps current owners in All | Passed |
| 39 | opening an owner and returning to the directory | Passed |
| 40 | properties directory lists the seeded demo portfolio | Passed |
| 41 | property search filters by name and address | Passed |
| 42 | portfolio status counts link to matching property filters | Passed |
| 43 | review status filter isolates the property needing status review | Passed |
| 44 | property cards disclose ownership shares and rental units | Passed |
| 45 | archived filter excludes seeded active properties and shows empty searches | Passed |
| 46 | opening a property and returning to the directory | Passed |
| 47 | create property opens the portfolio create workflow | Passed |
| 48 | providers directory lists the seeded demo providers | Passed |
| 49 | provider search filters by name | Passed |
| 50 | category filter shows the plumbing providers | Passed |
| 51 | provider cards show categories, services, areas and preference | Passed |
| 52 | empty search shows the no-providers state | Passed |
| 53 | opening a provider and returning to the directory | Passed |
| 54 | provider categories link opens the catalog | Passed |
| 55 | tenant directory shows search controls and validates short searches | Passed |
| 56 | tenant search finds a demo tenant by name | Passed |
| 57 | tenant search matches every demo tenant | Passed |
| 58 | tenant directory lists the full demo roster by default | Passed |
| 59 | opening a tenant and returning to the directory | Passed |
| 60 | tenant search shows the empty state for unknown names | Passed |

The first two final-release runs reported 58/60 and 57/60. The first exposed a stale page being read by the browser test. The second found one delayed Home Inventory read and a visible future expectation on a voided synthetic Lease. The expectation was separately voided. The next run passed 59 cases. Its only failure counted two retained voided synthetic checks as seed fixtures. The final run uses the same release, synchronizes pagination, allows 15 seconds for the Inventory loading state to clear, and checks the six expected checks and their lifecycle states by seeded property. A further full run on the same image reported 59/60 after a temporary sign-in screen interrupted the Home collections case.

## Manual checklist matrix

Closed **21 of the 36** previously open manual cases. **15 remain open.**

| ID | Case | Result | Evidence |
| --- | --- | --- | --- |
| G-01 | Landing & Redirect | Pass | Carried from the prior report. **Dec 1.** Root redirected to the canonical Home filters and showed hosted connection. |
| G-02 | Keyboard Shortcut & Search | Pass | Carried from the prior report. **Dec 1.** Both shortcuts and complete search flow worked. |
| G-03 | Unfinished Forms / Draft Recovery | Pass | Carried from the prior report. **Dec 1.** The labeled draft survived resume and was explicitly discarded. |
| G-04 | Theme Persistence | Pass | Carried from the prior report. **Dec 1.** The persisted appearance survived reload. Original preferences are restored after S-02. |
| G-05 | Responsive Narrow Nav & Overflow | Pass | Carried from the prior report. **Dec 1.** Drawer opened, navigated, closed, and fit at both widths. Desktop More was tested in S-02. |
| G-06 | Invalid Route Fallback | Pass | Carried from the prior report. **Dec 1.** Both intentional 404s returned to Home. |
| H-01 | Filters & URL Sync | Pass | Carried from the prior report. **Dec 1.** Maple House scope, both horizon changes, changed reporting end date and canonical defaults verified through browser URL. |
| H-02 | Manual Refresh | Pass | Carried from the prior report. **Dec 2.** Both Home reads returned HTTP 200. The button stayed focused, blocked reactivation while in flight, then re-enabled. Selected tab, 90-day horizon and dates survived. |
| H-03 | Work Queue Sub-tabs & Record Links | Pass | Current release. Keyboard Enter opened exact issue, payment, and upcoming records. Returning restored the active queue and original 90-day horizon. |
| H-04 | Full Collection Drill-downs | Pass | Carried from the prior report. **Dec 2.** Early Needs action opened a fresh 30-day collection without a stale cursor. Later all five collection links preserved the 30- and 90-day scopes and November dates. Back restored the scoped Home URL. |
| H-05 | Recorded Money & Inventory Links | Pass | Carried from the prior report. **Dec 1.** Reporting scope and vacancy filter verified. |
| P-01 | Portfolio Filters & Quick Links | Pass | Current release. Search, the five filter dimensions, four portfolio quick links, and the 14-property reset passed. Keyboard focus revealed About availability help explaining the difference from occupancy. |
| P-02 | Create Property (Validation + Happy Path) | Pass | Carried from the prior report. **Dec 1.** Required fields kept the form open; the synthetic property was created and opened. Cleanup archives it. |
| P-03 | Property Detail Sub-tabs (all 8) | Pass | Carried from the prior report. **Dec 1.** Initial browser verified all eight tabs on both seeded and synthetic properties, including Documents. This run confirmed Rent opens with the selected property and date range. The live automated suite also verified navigation back to the property directory. |
| P-04 | Units / Spaces CRUD | Pass | Current release. The suite added through Property setup was renamed, archived and restored. The property read and Suite card retained the same rental identity and active status. |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Pass | Carried from the prior report. Expense-seed release. Property name, secondary address and notes persisted. The browser changed synthetic ownership from 60/40 to 50/50, archived the property, and verified it appears only in Archived. |
| P-06 | Information Review / Coverage Flow | Pass | Carried from the prior report. Expense-seed release. From the synthetic property overview, opened Maintenance information review, saved a review note, and returned to the same property. |
| O-01 | Directory Filters & Links | Pass | Carried from the prior report. **Dec 1.** Search, all three filters, clear and concerns navigation verified. |
| O-02 | Owner Detail Sub-tabs (all 7) | Pass | Current release. Expanded an archived synthetic property’s former relationship and verified a separate retained prior period. The former link opened property history. All seven tabs, current-property activity scope, and the owner/date Money handoff passed. |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Pass | Carried from the prior report. Expense-seed release. A labeled owner attached to a synthetic property appeared in Owners. Browser contact add and edit persisted and were visible after return to Details. |
| T-01 | Default Roster and Search | Pass | Carried from the prior report. **Dec 1.** Default roster, short-query validation, match, include-archived control and reset passed. |
| T-02 | Create Tenant (Validation + Happy Path) | Pass | Carried from the prior report. Expense-seed release. Blank form did not create a record. Browser created a labeled tenant with an email and preference, and the detail and API showed both after reload. |
| T-03 | Edit Tenant, Contact Methods & Official ID | Pass | Carried from the prior report. Expense-seed release. Updated the contact preference and added a synthetic driver’s-license suffix in the browser. Only the masked suffix was displayed after reload. |
| T-04 | Archive & Restore Tenant | Pass | Carried from the prior report. **Dec 1.** Archived-only search visibility, restore and final archive verified. |
| L-01 | Lease List, Filter & Pagination | Partial | Current release. All six statuses and the exact signed lease detail passed. No next-page control rendered at the current count. |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Pass | Carried from the prior report. Expense-seed release. Browser rejected an inverted date range, then created a draft linking the synthetic property and tenant. The draft edit persisted on reload. The same browser-created and edited draft was voided from Corrections and voiding and remained in the Voided directory. |
| L-03 | Lease Documents & Inspections | Partial | Current release. A signed Lease workspace displayed its inspection and document/evidence entries. Upload and inspection writes on a separate synthetic lease remain open. |
| L-04 | Inspection Templates | Pass | Carried from the prior report. **Dec 2.** Browser template create, persisted edit and archive passed. The archived template was absent from the active list and Back returned to Leasing. |
| M-01 | `Rent` (`/money?tab=rent`) | Pass | Carried from the prior report. **Dec 1.** Record status including Voided, all six timeliness values, dates and detail payment actions were exercised. The checklist allows inspecting payment actions when using the existing seed. The full UI suite verified paid, partial and unpaid filters and Birch's current rent. |
| M-02 | `Received rent` (`/money?tab=receipts`) | Partial | Current release. Browser voided the synthetic receipt and recorded a replacement tied to the original. The Voided filter preserved history. The current receipt detail exposes no in-place edit action. |
| M-03 | `Expenses` (`/money?tab=expenses`) | Pass | Current release. The expense filters accepted named records, evidence and dates. The browser validated, created, attached evidence to, refunded and voided the uniquely labeled expense. The voided list preserved the exact record. |
| M-04 | `Deposits` (`/money?tab=deposits`) | Partial | Current release. expect(locator).toBeVisible() failed Locator: locator('#workspace-content').getByText('Home, unit or suite', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" locator('#workspace-content').getByText('Home, unit or suite', { exact: true }) with timeout 5000ms |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Partial | Current release. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for locator('select[name="spaceId"]') - locator resolved to <select name="spaceId" aria-busy="false">…</select> - attempting select option action 2 × waiting for element to be visible and enabled - did not find some options - retrying select option action - waiting 20ms |
| M-06 | `Owner reports` (`/money?tab=reports`) | Partial | Current release. Report lifecycle status and dates updated the URL. Evidence and linked receipt filters are absent; synthetic create/verify/reject remains open. |
| M-07 | `Expense categories` (`/money?tab=categories`) | Pass | Carried from the prior report. **Dec 2.** Created, edited and archived a synthetic category in the browser. The detail retains archive history and exposes Restore. |
| M-08 | `Reporting` (`/money?tab=reporting`) | Pass | Carried from the prior report. **Dec 1.** Home and Reporting expenses matched for the explicit November range. An inverted range displayed an alert. All three property states passed in the earlier browser run. |
| MT-01 | `Issues` Filters & `More filters` | Pass | Carried from the prior report. Expense-seed release. All checklist issue filters applied, including the reported-date bounds. Clear filters restored the seeded Work directory. |
| MT-02 | Report Issue & Detail Lifecycle | Pass | Carried from the prior report. Expense-seed release. Blank issue form was blocked. Browser creation, start and resolution succeeded, and the resolved issue retained its reason after reload. |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Partial | Carried from the prior report. Carried from the previous release. **Dec 1.** Quote and appointment panels verified. Full cross-link and mutation lifecycle still needs coverage. SMOKE-05 scheduled and finished an appointment and checked Home parity. [Full case](interaction-test-plan.md). |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Pass | Current release. The previously browser-created concern appeared under the exact owner, property, status, priority and date selections. Tenant and type filters updated the URL. Browser dismissal persisted with history. |
| PR-01 | Filters, `More filters` & Pagination | Partial | Current release. expect(locator).toBeVisible() failed Locator: getByLabel('Show providers', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByLabel('Show providers', { exact: true }) with timeout 5000ms |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Pass | Current release. Browser blocked blank create, created a provider, saved preference, category and reference, verified archived-only directory visibility, and restored it. |
| PR-03 | Provider Categories Link & CRUD | Pass | Carried from the prior report. **Dec 2.** Created and edited a browser-only synthetic category, archived it, verified its reason in the archive history, and restored the original active count. |
| S-01 | Appearance & Home Refresh | Pass | Carried from the prior report. **Dec 1.** Appearance persistence covered by G-04. Browser refresh preference persisted and was restored. |
| S-02 | Navigation Order & Visibility | Pass | Carried from the prior report. **Dec 1.** Reorder saved and Providers was accessible in desktop More. Exact initial preferences restored in cleanup. |
| S-03 | AI Assistance (`/settings/ai`) | Blocked by plan | Carried from the prior report. **Dec 1.** HTTP 200 with the documented Free Pilot restriction. Model and draft mutations cannot run on this plan. |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Pass | Current release. Browser created the labeled Office and two suites, then added, edited, archived, restored and classified a third suite. The occupancy tab and Owner concerns suite filter showed the correct records. |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Pass | Carried from the prior report. Expense-seed release. Browser scheduled, rescheduled, replaced and cancelled a future suite occupancy. Current occupancy stayed unchanged and the scheduled panel disappeared. |
| P2-OW-01 | `Change ownership` & Share Validation | Pass | Current release. Inline owner creation rejected 60/60, then saved 50/50. The browser showed both ownership shares and preserved a deliberately unrecorded share on the owner’s related property. |
| P2-OW-02 | Primary Contact Switching & Removal | Pass | Current release. Primary removal was blocked while an alternative existed. The browser switched the primary, then removed and restored the old email. |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Pass | Current release. A single owner identity gained the tenant and provider roles from the browser; all three workspaces displayed the same persisted contact and party ID. |
| P2-PR-01 | Provider Sub-records Lifecycle | Pass | Current release. Category assignments were added, archived and restored. Earlier browser tests on this release completed add, edit, archive and restore for services, areas, work history and reputation links. |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Pass | Current release. A provider without an official ID could not be assigned. The synthetic ID was masked by default and explicitly shown and hidden. The same provider was then assigned and the engagement ended. |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Pass | Current release. Draft rent and participant add/edit/remove persisted. Signing initially rejected a participant with no ID. A browser-recorded synthetic ID enabled signing, and the future lease was eligible for cleanup. |
| P2-LS-02 | Renewal Options | Pass | Current release. A browser-created renewal was edited and declined on the signed synthetic Lease. The choice and notes remained in history and no successor Lease was generated. |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Partial | Carried from the prior report. Carried from the previous release. **Dec 1.** Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. [Full case](interaction-test-plan.md). |
| P2-LS-04 | `Void lease` Discovery & Execution | Pass | Carried from the prior report. Expense-seed release. Compared historical signed and Draft action menus. Browser voided the labeled draft and the Voided directory retained its record. |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Partial | Current release. The browser blocked incomplete allocation, then recorded the exact $150 partial receipt and the $1,500 two-period split. The timeliness review POST returned HTTP 409 and blocked the remaining review and browser void steps. The exact rejection code was not captured. All synthetic receipts and expectations were voided during cleanup. |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Partial | Current release. expect(locator).toBeVisible() failed Locator: locator('.saved-item, section[aria-label="Committed result"]') Expected: visible Received: hidden Timeout: 12000ms Call log: - Expect "toBeVisible" locator('.saved-item, section[aria-label="Committed result"]') with timeout 12000ms |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Pass | Current release. Category correction blocked a missing reason. With a reason, the category and notes persisted. A $4.27 refund reduced the scoped reporting total by $4.27; voiding it restored the total. |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Partial | Carried from the prior report. Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise verified draft, approved and completed settlements. [Full case](interaction-test-plan.md). |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Partial | Carried from the prior report. Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed verification and rejection for synthetic owner rent reports. [Full case](interaction-test-plan.md). |
| P2-MT-01 | Edit Issue & Correct Reporter | Pass | Current release. A browser edit persisted, a missing reporter correction reason was rejected without changing attribution, and the confirmed staff correction kept the property, report time, and lifecycle state. |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Pass | Current release. Two quotes were recorded, one was withdrawn, the other assigned and ended. Direct assignment of an Avoid provider required an explicit checkbox and exception reason and preserved the separate assignment history. |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Pass | Current release. Browser journal entry persisted through the Start work and Return to open transitions. Earlier checks on this release verified appointment reschedule, cost context and void, and expense-link archive without voiding the Finance expense. |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Partial | Current release. expect(locator).toBeVisible() failed Locator: locator('.saved-item, section[aria-label="Committed result"]') Expected: visible Timeout: 12000ms Error: element(s) not found Call log: - Expect "toBeVisible" locator('.saved-item, section[aria-label="Committed result"]') with timeout 12000ms |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Pass | Carried from the prior report. Expense-seed release. Set waiting, verified it on Home, rescheduled, removed the follow-up date, and cleared waiting through the browser. Task stayed open throughout. |
| P2-TK-03 | Task Reminders | Pass | Carried from the prior report. Expense-seed release. On an unlinked synthetic task, both browser-time reminders displayed and were acknowledged and dismissed independently of Task status. |
| P2-TK-04 | Conversations Draft → Record → Correct | Pass | Current release. Browser created and edited a draft, recorded it and corrected its subject with a reason. The original was superseded and both records preserved the original occurrence time. |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Partial | Current release. Browser retained, imported with evidence, corrected, dismissed, reopened and superseded labeled sources. The exact origin filter worked. More than one matching page remains untested. |
| P2-FL-01 | Attach, Download & Archive Evidence | Pass | Carried from the prior report. Expense-seed release. Browser upload, metadata, exact downloaded bytes, and archive with reason were verified. The archived association and bytes remain in history. |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Pass | Current release. Three tabs loaded the same revision. Both first autosave and submission from an already saved stale draft returned the specific HTTP 409 and retained input. Explicit review showed the first tab’s saved title. Confirmation then allowed the second tab to save. The Settings conflict was verified in the previous pass. |

## Cleanup

- CLEANUP-TASK-CONFLICT. Pass. The uniquely labeled task is cancelled and both test drafts were removed.
- CLEANUP-EXPENSE. Pass. Only the labeled expense and its active refund were voided as needed.
- CLEANUP-OFFICE. Pass. Only the labeled office was archived; its synthetic future occupancy was cancelled.
- CLEANUP-TEST-OWNERSHIP. Pass. Closed the labeled client relationship and archived the property and identity. Recovery is empty and history remains.
- CLEANUP-OWNER-PROPERTY. Pass. Synthetic owner property archived.
- CLEANUP-OWNER. Pass. Synthetic owner identity archived.
- CLEANUP-PROVIDER. Pass. Archived the labeled provider and identity and checked its form cleanup.
- CLEANUP-PROVIDER-CHILDREN. Pass. Labeled provider and identity were archived. Child history was retained and recovery is empty.
- CLEANUP-ISSUE. Pass. Labeled issue cancelled.
- CLEANUP-ASSIGNMENT-ISSUE. Pass. The labeled issue was cancelled and its assignment history was retained.
- CLEANUP-PROVIDER-d7739771. Pass. The labeled provider and its identity were archived.
- CLEANUP-PROVIDER-7a1cf667. Pass. The labeled provider and its identity were archived.
- CLEANUP-PREPAID-LEASE. Pass. Scheduled checks are terminal and the future synthetic lease is voided.
- CLEANUP-PREPAID-TENANT. Pass. Labeled test tenant archived.
- CLEANUP-PREPAID-PROPERTY. Pass. Labeled test property archived.
- CLEANUP-CONVERSATION-RECOVERY. Pass. Discarded the exact labeled conversation draft. Recovery is empty.
- CLEANUP-PREPAID-EXPECTATIONS. Pass. Voided the remaining future rent expectation on the archived synthetic property. Its lease was already voided.
- CLEANUP-PROVIDER-ROLE. Pass. The labeled provider role is archived.
- CLEANUP-TENANT-ROLE. Pass. The labeled tenant role is archived.
- CLEANUP-PROVIDER-CHILD-EVIDENCE. Pass. Browser passed full sub-record lifecycle for service, area, work_history, reputation_link.
- CLEANUP-CONCERN. Follow-up needed. POST /api/owner-concerns/45c6888d-2ad9-488c-81cb-5db4e6524e4b/dismiss 422 request_validation
- CLEANUP-CONVERSATION. Follow-up needed. Expected values to be strictly equal: 1 !== 0
- CLEANUP-CONCERN-FINAL. Pass. The labeled concern is dismissed.
- CLEANUP-CONVERSATION. Pass. The labeled unlinked conversation is retained in the official superseded history. No unfinished form remains.
- CLEANUP-LEASE-DEPTH. Pass. The uniquely labeled synthetic lease was voided.
- CLEANUP-LEASE-TENANT-24ada6ee. Pass. The labeled tenant was archived.
- CLEANUP-LEASE-TENANT-482c57f6. Pass. The labeled tenant was archived.
- CLEANUP-LEASE-PROPERTY. Pass. The labeled property was archived.
- CLEANUP-TASK-e5c5d5a4. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-TASK-2c4ace0d. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-RETAINED-SOURCES. Follow-up needed. Expected values to be strictly equal: + actual - expected + undefined - 'synthetic-checklist-a2e3f402'
- CLEANUP-LEASE-TENANT-8c58728e. Pass. The labeled tenant was archived.
- CLEANUP-LEASE-TENANT-cfb77073. Pass. The labeled tenant was archived.
- CLEANUP-INTAKE-FINAL. Pass. Verified exact synthetic provenance, dismissed both live review items, and retained superseded evidence history. Recovery is empty.
- CLEANUP-MAINTENANCE-EVIDENCE. Pass. Verified steps: appointment reschedule, cost context and void.
- CLEANUP-MAINTENANCE-DEPTH. Pass. The labeled issue and appointment are terminal.
- CLEANUP-MAINTENANCE-FINANCE. Pass. The labeled Finance expense was separately voided.
- CLEANUP-MANUAL-EXPENSE. Pass. The labeled expense and refund are terminal. Test evidence is retained with the voided expense.
- CLEANUP-MAINTENANCE-EVIDENCE. Pass. Verified steps: appointment reschedule, cost context and void, expense link and archive without altering Finance.
- CLEANUP-RENT-DEPTH. Pass. The labeled lease, receipts and rent expectations are voided and retained only as history.
- CLEANUP-RENT-TENANT. Pass. Labeled rent fixture tenant archived.
- CLEANUP-RENT-PROPERTY. Pass. Labeled rent fixture property archived.
- CLEANUP-JOURNAL-ISSUE. Pass. Labeled journal issue was cancelled and no unfinished form remains.

```text
/home 200 no-store, no-transform selfScript=true beacon=false
/settings 200 no-store, no-transform selfScript=true beacon=false
/nonexistent-route 404 no-store, no-transform selfScript=true beacon=false
/properties/not-a-uuid/overview 404 no-store, no-transform selfScript=true beacon=false
Settings 200 ready
Unfinished forms 200 0
Forms 0 []
Final active property, tenant, and provider counts 14 12 20
```

## Open cases

Steps below follow the interaction checklist. For cases without a fresh browser result, the prior report carries the latest evidence.

### L-01 Lease List, Filter & Pagination

1. Filter by each `Lease status` (`All statuses`, `Draft`, `Signed`, `Ended`, `Terminated`, `Voided`); check pagination controls; open an existing signed lease (`/leases/:id`)

**Expected result** Filter updates list accurately; detail view renders lease terms, parties, dates, and linked sections.

**Actual result** All six statuses and the exact signed lease detail passed. No next-page control rendered at the current count.

### L-03 Lease Documents & Inspections

1. Inside a lease detail view, check document upload/linking and inspection creation (`/inspections/:id`) if available

**Expected result** Sub-flows open without errors; any created inspection can be edited/completed or archived.

**Actual result** A signed Lease workspace displayed its inspection and document/evidence entries. Upload and inspection writes on a separate synthetic lease remain open.

### M-02 `Received rent` (`/money?tab=receipts`)

1. Test the date range and `Payment status`. Open a receipt card using its received-date title; on a `[UI-TEST]` receipt, test edit/replace/void lifecycle

**Expected result** The default `Recorded` view excludes voided receipts. Selecting `Voided` shows only voided receipts.

**Actual result** Browser voided the synthetic receipt and recorded a replacement tied to the original. The Voided filter preserved history. The current receipt detail exposes no in-place edit action.

### M-04 `Deposits` (`/money?tab=deposits`)

1. Test `Settlement state`, `Recorded deadline state`, and `Unresolved deposit balance`. Open `More filters` to select a `Home, unit or suite` by name; click `Create deposit account`, create `[UI-TEST]` deposit account, open detail view, test record transaction / settlement draft / void if supported

**Expected result** Deposit account creation and balance calculations render accurately.

**Actual result** `/money`. expect(locator).toBeVisible() failed Locator: locator('#workspace-content').getByText('Home, unit or suite', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" locator('#workspace-content').getByText('Home, unit or suite', { exact: true }) with timeout 5000ms

### M-05 `Scheduled checks` (`/money?tab=checks`)

1. Test `Check lifecycle` and `Deposit eligibility`. Open `More filters` to select a `Home, unit or suite` and `Payer` by name, and verify that `Rent period` shows only periods for the selected rental; if check creation is accessible from rent/lease context, test creating and voiding a `[UI-TEST]` scheduled check

**Expected result** Filters work cleanly on empty and populated states.

**Actual result** `/money`. locator.selectOption: Timeout 9000ms exceeded. Call log: - waiting for locator('select[name="spaceId"]') - locator resolved to <select name="spaceId" aria-busy="false">…</select> - attempting select option action 2 × waiting for element to be visible and enabled - did not find some options - retrying select option action - waiting 20ms

### M-06 `Owner reports` (`/money?tab=reports`)

1. Click `Record owner rent report`, test validation, create a `[UI-TEST]` owner report, filter by `Report status` and received date, test evidence and linked receipt filters under `More filters`, then verify or reject the report

**Expected result** Report appears in list and transitions status cleanly.

**Actual result** Report lifecycle status and dates updated the URL. Evidence and linked receipt filters are absent; synthetic create/verify/reject remains open.

### MT-03 Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses)

1. Inside `[UI-TEST] Leaky Faucet`, add a quote, schedule an appointment, create/complete a follow-up task (`/tasks`), log a conversation (`/conversations`), and verify cross-links back to Home (`Upcoming` / `Calendar and appointments`)

**Expected result** Each sub-workflow saves, updates the issue journal, and reflects on Home when scheduled.

**Actual result** Carried from the previous release. **Dec 1.** Quote and appointment panels verified. Full cross-link and mutation lifecycle still needs coverage. SMOKE-05 scheduled and finished an appointment and checked Home parity. [Full case](interaction-test-plan.md).

### PR-01 Filters, `More filters` & Pagination

1. Test `Search providers`, `Preference`, `Category`, expand `More filters` (`Show providers`, `Category assignment`, `Service`, `Service area`, `Has references`), `Clear filters`, and `Provider pages` pagination

**Expected result** Filters and pagination update the 20-provider list cleanly.

**Actual result** `/providers`. expect(locator).toBeVisible() failed Locator: getByLabel('Show providers', { exact: true }) Expected: visible Timeout: 5000ms Error: element(s) not found Call log: - Expect "toBeVisible" getByLabel('Show providers', { exact: true }) with timeout 5000ms

### P2-LS-03 Inspection Checklist, Correction & Condition Comparison

1. Create a move-in inspection draft, run `Edit inspection checklist`, attach evidence, finalize; run `Correct finalized inspection` and finalize the correction (confirm original is retained); create a move-out inspection and run `Review condition comparison`

**Expected result** Checklist edits, correction lineage, and condition comparison decision save cleanly without auto-creating deductions.

**Actual result** Carried from the previous release. **Dec 1.** Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. [Full case](interaction-test-plan.md).

### P2-MN-01 Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation

1. On `[UI-TEST-P2]` rent expectations, record a partial payment (verify unallocated-total validation blocks mismatched submit), then record a multi-period payment using `Allocate remaining…`; test `Review rent timeliness` (mark missed / clear missed) and `Void rent expectation`

**Expected result** Allocations split accurately across periods; timeliness decisions and voided expectations update balances and history.

**Actual result** `/money`. The browser blocked incomplete allocation, then recorded the exact $150 partial receipt and the $1,500 two-period split. The timeliness review POST returned HTTP 409 and blocked the remaining review and browser void steps. The exact rejection code was not captured. All synthetic receipts and expectations were voided during cleanup.

- `POST /api/rent-expectations/2853c135-57d0-4781-9249-9e478f90566a/timeliness-reviews` returned HTTP 409.

- Browser recorded Failed to load resource: the server responded with a status of 409 ().

### P2-MN-02 Prepaid Check Deposit, Return & Replace

1. Schedule a `[UI-TEST-P2]` prepaid check; test `Replace prepaid check` (verify predecessor lineage); on an eligible check, run `Deposit prepaid check` (creating/adopting receipt) and `Return prepaid check`

**Expected result** Deposit creates/links receipt; Return reverses receipt and reopens the expectation balance cleanly.

**Actual result** `/money`. expect(locator).toBeVisible() failed Locator: locator('.saved-item, section[aria-label="Committed result"]') Expected: visible Received: hidden Timeout: 12000ms Call log: - Expect "toBeVisible" locator('.saved-item, section[aria-label="Committed result"]') with timeout 12000ms

### P2-MN-04 Full Deposit Settlement Lifecycle

1. On a `[UI-TEST-P2]` deposit account with a held receipt, run `Prepare deposit settlement` → `Add`/`Edit`/`Delete` settlement deduction, credit, and deduction source (file/inspection/expense/expectation) → `Approve deposit settlement` → `Record deposit refund` (partial, then remainder) → `Complete deposit settlement`; also test `Void deposit receipt` / `Void deposit settlement` on a second test deposit

**Expected result** Frozen approval, partial vs full refund tracking, zero-balance completion guard, and void lineage work without errors.

**Actual result** Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise verified draft, approved and completed settlements. [Full case](interaction-test-plan.md).

### P2-MN-05 Owner Rent Report Full Lifecycle

1. On an owner-managed property (`[UI-TEST-P2] Harbor Plaza`), run `Record owner rent report` → `Edit owner rent report` → `Verify owner rent report` (test adopting existing receipt vs creating receipt); create a second report and `Reject owner rent report` with explanation

**Expected result** Pending reports do not inflate received income; verified report counts the Finance receipt exactly once; rejected report retains explanation.

**Actual result** Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed verification and rejection for synthetic owner rent reports. [Full case](interaction-test-plan.md).

### P2-TK-01 Tasks Quick Add, Timed Deadlines, Time Zones & DST

1. On `/tasks`, test Quick add (all-day) and `Optional Task details` (`Due at` timed + `Due time zone`, plus a DST-skipped local time like `2026-03-08 02:30 America/Los_Angeles`); test status/priority/due-window filters, `Start`, `Edit`, `Cancel`, `Reopen`, and `Delete task`

**Expected result** DST-skipped time is rejected without losing form input; all task lifecycle states and filters work cleanly.

**Actual result** `/tasks`. expect(locator).toBeVisible() failed Locator: locator('.saved-item, section[aria-label="Committed result"]') Expected: visible Timeout: 12000ms Error: element(s) not found Call log: - Expect "toBeVisible" locator('.saved-item, section[aria-label="Committed result"]') with timeout 12000ms

### P2-TK-05 Retained Sources (`/conversations?intake=true`)

1. Open `/conversations?intake=true`; test `Retain source`, `Import source evidence`, `Correct source`, `Supersede source`, `Dismiss source`, `Reopen source`, plus filters and pagination

**Expected result** Full retained-source lifecycle persists with provenance, duplicate checks, and revision history.

**Actual result** Browser retained, imported with evidence, corrected, dismissed, reopened and superseded labeled sources. The exact origin filter worked. More than one matching page remains untested.

## Receipt correction checklist

1. Open Money → Received rent and open an active seeded receipt.

**Expected result** M-02 includes in-place edit, replacement, and void.

**Actual result** The browser showed Void payment and the receipt’s original allocations. It exposed no in-place edit action. A synthetic void-and-replacement sequence remains open.

**Cleanup** Read-only.

## Maintenance multi-status pagination

1. Open Demo A Maintenance and deselect Resolved and Cancelled.
2. Compare the first page with the remaining pages under Next issues.

**Expected result** Active issues should use the usual page size and the empty state should represent the whole filtered result.

**Actual result** The first page held seven active issues and exposed Next issues. The browser applies multiple selected statuses after the API paginates. A sparse page remains possible even when more matching records exist. The final suite verifies all seeded active issues across pages.

**Cleanup** Read-only.

## Home sign-in interruption during collection verification

1. Open the authenticated Demo A Home page and wait for Calendar and appointments and Information review links.

**Expected result** The links render after bootstrap and the Home read.

**Actual result** The browser initially received HTTP 200 from `/home`, `/api/hosted/session`, `/api/operator/bootstrap`, `/api/hosted/settings`, `/api/operator/changes`, and `/api/operator/home/attention`. The full Home read and a second session request had no completed HTTP response in the trace. The browser showed **Sign-in is temporarily unavailable** instead of the Calendar link. The trace establishes the interruption and leaves the transport cause open.

**Cleanup** Read-only.

## Home Inventory readiness and synthetic Finance history

1. Open Home and wait for Inventory to display the scope and both links.

**Observed** The earlier run stopped at five seconds with the Inventory region still showing its loading state. It produced no assertion evidence about the terminal state. The rerun allows 15 seconds for the first loaded marker.

2. Open Money → Rent after voiding a future synthetic Lease that has a synchronized schedule.

**Observed** A future synthetic expectation remained in both the default and Unpaid lists until separately voided using the Finance lifecycle. The exact synthetic record and cleanup were verified.

## Earlier investigations

The one-off Lease directory 422, earlier Providers transport timeouts, and the Free Pilot AI restriction remain in the [prior report](live-interaction-test-results-2026-12-02-expense-seed.md).
