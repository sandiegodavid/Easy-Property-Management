# Demo A Home latency and Money checklist verification

**Date** December 2, 2026 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Previous release](live-interaction-test-results-2026-12-02-home-session.md) · [Checklist](interaction-test-plan.md) · [Remediation](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md#home-latency-and-money-checklist-checkpoint)

## Release and qualification

Demo A reached readiness on `pilot0-20261202-211f7ad5-home-latency` (`sha256:6196119f8d174a693124bf37be945d1fd46862d8f07f0196c5e6bd681523f7ca`) after verification of off-host point `1b9da8b9-4621-4f4d-81fa-f242f5022822`.
The release archive SHA-256 was `6ff071cea2d44a22c7b5a383b7b5283435b3737799d85eb1016af6a4a4e4270c`. The staged image completed two isolated seed runs with 219 journal entries and two evidence files per run. The current Demo A dataset and existing records were retained.

Ruff and frontend lint, formatting and type checks passed. All 88 selected Home and Owner accounting tests passed, including source composition, pagination, rollback and restore. The qualification build verified the seed and its replay.
The packaged release passed three isolated Finance workflows and both date-controlled inspection cases after updating test selectors to match the current confirmation wording. The inspection checks verified finalized correction lineage and move-out condition comparison.

## Live smoke checks

**5 passed, 0 failed, 0 skipped.**

| ID | Case | Result |
| --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Passed |
| SMOKE-02 | Home dashboard, search and multi-source overview read parity | Passed |
| SMOKE-03 | Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Passed |
| SMOKE-04 | Financial ledger, reporting parity and logical storage accounting | Passed |
| SMOKE-05 | Maintenance issue, appointment scheduling, Home calendar and finish flow | Passed |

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

## Home performance sample

| Release | Successful reads | Full request median/max | Links visible median/max |
| --- | --- | --- | --- |
| Previous | 8 / 8 | 2043 / 2790 ms | 2394 / 3118 ms |
| Updated | 8 / 8 | 1162 / 1365 ms | 1568 / 1861 ms |

Each sample opened Home in a new signed-in tab and measured the full API request and calendar link readiness. Eight serial requests provide a comparison of this run. The independent local browser gate measured 663 ms initial p95, 341 ms collection p95, 313 ms refresh p95 and 31 ms shell feedback p95.

## Manual checklist matrix

Closed **8 of the 8** outstanding cases (two checklist discrepancies and six workflow cases). **0 remain open.**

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
| H-03 | Work Queue Sub-tabs & Record Links | Pass | Keyboard Enter opened exact issue, payment, and upcoming records. Returning restored the active queue and original 90-day horizon. |
| H-04 | Full Collection Drill-downs | Pass | Carried from the prior report. **Dec 2.** Early Needs action opened a fresh 30-day collection without a stale cursor. Later all five collection links preserved the 30- and 90-day scopes and November dates. Back restored the scoped Home URL. |
| H-05 | Recorded Money & Inventory Links | Pass | Carried from the prior report. **Dec 1.** Reporting scope and vacancy filter verified. |
| P-01 | Portfolio Filters & Quick Links | Pass | Search, the five filter dimensions, four portfolio quick links, and the 14-property reset passed. Keyboard focus revealed About availability help explaining the difference from occupancy. |
| P-02 | Create Property (Validation + Happy Path) | Pass | Carried from the prior report. **Dec 1.** Required fields kept the form open; the synthetic property was created and opened. Cleanup archives it. |
| P-03 | Property Detail Sub-tabs (all 8) | Pass | Carried from the prior report. **Dec 1.** Initial browser verified all eight tabs on both seeded and synthetic properties, including Documents. This run confirmed Rent opens with the selected property and date range. The live automated suite also verified navigation back to the property directory. |
| P-04 | Units / Spaces CRUD | Pass | The suite added through Property setup was renamed, archived and restored. The property read and Suite card retained the same rental identity and active status. |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Pass | Carried from the prior report. Expense-seed release. Property name, secondary address and notes persisted. The browser changed synthetic ownership from 60/40 to 50/50, archived the property, and verified it appears only in Archived. |
| P-06 | Information Review / Coverage Flow | Pass | Carried from the prior report. Expense-seed release. From the synthetic property overview, opened Maintenance information review, saved a review note, and returned to the same property. |
| O-01 | Directory Filters & Links | Pass | Carried from the prior report. **Dec 1.** Search, all three filters, clear and concerns navigation verified. |
| O-02 | Owner Detail Sub-tabs (all 7) | Pass | Expanded an archived synthetic property’s former relationship and verified a separate retained prior period. The former link opened property history. All seven tabs, current-property activity scope, and the owner/date Money handoff passed. |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Pass | Carried from the prior report. Expense-seed release. A labeled owner attached to a synthetic property appeared in Owners. Browser contact add and edit persisted and were visible after return to Details. |
| T-01 | Default Roster and Search | Pass | Carried from the prior report. **Dec 1.** Default roster, short-query validation, match, include-archived control and reset passed. |
| T-02 | Create Tenant (Validation + Happy Path) | Pass | Carried from the prior report. Expense-seed release. Blank form did not create a record. Browser created a labeled tenant with an email and preference, and the detail and API showed both after reload. |
| T-03 | Edit Tenant, Contact Methods & Official ID | Pass | Carried from the prior report. Expense-seed release. Updated the contact preference and added a synthetic driver’s-license suffix in the browser. Only the masked suffix was displayed after reload. |
| T-04 | Archive & Restore Tenant | Pass | Carried from the prior report. **Dec 1.** Archived-only search visibility, restore and final archive verified. |
| L-01 | Lease List, Filter & Pagination | Pass | Exercised all six statuses, opened a signed lease, and verified Next and First with an actual second API page. |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Pass | Carried from the prior report. Expense-seed release. Browser rejected an inverted date range, then created a draft linking the synthetic property and tenant. The draft edit persisted on reload. The same browser-created and edited draft was voided from Corrections and voiding and remained in the Voided directory. |
| L-03 | Lease Documents & Inspections | Pass | Used a synthetic signed lease to upload and expose the download of its retained document, then created and opened its linked move-in inspection. |
| L-04 | Inspection Templates | Pass | Carried from the prior report. **Dec 2.** Browser template create, persisted edit and archive passed. The archived template was absent from the active list and Back returned to Leasing. |
| M-01 | `Rent` (`/money?tab=rent`) | Pass | Carried from the prior report. **Dec 1.** Record status including Voided, all six timeliness values, dates and detail payment actions were exercised. The checklist allows inspecting payment actions when using the existing seed. The full UI suite verified paid, partial and unpaid filters and Birch's current rent. |
| M-02 | `Received rent` (`/money?tab=receipts`) | Pass | Voided the original, recorded a replacement, and verified the original reason and lineage. Recorded showed the replacement, and Voided retained the original. |
| M-03 | `Expenses` (`/money?tab=expenses`) | Pass | The expense filters accepted named records, evidence and dates. The browser validated, created, attached evidence to, refunded and voided the uniquely labeled expense. The voided list preserved the exact record. |
| M-04 | `Deposits` (`/money?tab=deposits`) | Pass | Selected deposit filters and recorded a synthetic account, funded receipt and settlement draft. The financial amounts were checked on the source records. |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Pass | All check-status and eligibility values, the named payer, rental, and its exact rent period worked. A browser-created scheduled check was voided and retained. |
| M-06 | `Owner reports` (`/money?tab=reports`) | Pass | Created and rejected a labeled report in the browser. Report state, date, supporting evidence and linked receipt filters combined and excluded the report when it had no linked receipt. |
| M-07 | `Expense categories` (`/money?tab=categories`) | Pass | Carried from the prior report. **Dec 2.** Created, edited and archived a synthetic category in the browser. The detail retains archive history and exposes Restore. |
| M-08 | `Reporting` (`/money?tab=reporting`) | Pass | Carried from the prior report. **Dec 1.** Home and Reporting expenses matched for the explicit November range. An inverted range displayed an alert. All three property states passed in the earlier browser run. |
| MT-01 | `Issues` Filters & `More filters` | Pass | Carried from the prior report. Expense-seed release. All checklist issue filters applied, including the reported-date bounds. Clear filters restored the seeded Work directory. |
| MT-02 | Report Issue & Detail Lifecycle | Pass | Carried from the prior report. Expense-seed release. Blank issue form was blocked. Browser creation, start and resolution succeeded, and the resolved issue retained its reason after reload. |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Pass | Saved a linked quote, appointment, follow-up and recorded conversation, with the appointment present on Home and the follow-up completed. |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Pass | The previously browser-created concern appeared under the exact owner, property, status, priority and date selections. Tenant and type filters updated the URL. Browser dismissal persisted with history. |
| PR-01 | Filters, `More filters` & Pagination | Pass | Verified provider search, preferences, category and all five advanced controls. Next and Back to first page used the actual all-status API cursor. |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Pass | Browser blocked blank create, created a provider, saved preference, category and reference, verified archived-only directory visibility, and restored it. |
| PR-03 | Provider Categories Link & CRUD | Pass | Carried from the prior report. **Dec 2.** Created and edited a browser-only synthetic category, archived it, verified its reason in the archive history, and restored the original active count. |
| S-01 | Appearance & Home Refresh | Pass | Carried from the prior report. **Dec 1.** Appearance persistence covered by G-04. Browser refresh preference persisted and was restored. |
| S-02 | Navigation Order & Visibility | Pass | Carried from the prior report. **Dec 1.** Reorder saved and Providers was accessible in desktop More. Exact initial preferences restored in cleanup. |
| S-03 | AI Assistance (`/settings/ai`) | Blocked by plan | Carried from the prior report. **Dec 1.** HTTP 200 with the documented Free Pilot restriction. Model and draft mutations cannot run on this plan. |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Pass | Browser created the labeled Office and two suites, then added, edited, archived, restored and classified a third suite. The occupancy tab and Owner concerns suite filter showed the correct records. |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Pass | Carried from the prior report. Expense-seed release. Browser scheduled, rescheduled, replaced and cancelled a future suite occupancy. Current occupancy stayed unchanged and the scheduled panel disappeared. |
| P2-OW-01 | `Change ownership` & Share Validation | Pass | Inline owner creation rejected 60/60, then saved 50/50. The browser showed both ownership shares and preserved a deliberately unrecorded share on the owner’s related property. |
| P2-OW-02 | Primary Contact Switching & Removal | Pass | Primary removal was blocked while an alternative existed. The browser switched the primary, then removed and restored the old email. |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Pass | A single owner identity gained the tenant and provider roles from the browser; all three workspaces displayed the same persisted contact and party ID. |
| P2-PR-01 | Provider Sub-records Lifecycle | Pass | Category assignments were added, archived and restored. Earlier browser tests on this release completed add, edit, archive and restore for services, areas, work history and reputation links. |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Pass | A provider without an official ID could not be assigned. The synthetic ID was masked by default and explicitly shown and hidden. The same provider was then assigned and the engagement ended. |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Pass | Draft rent and participant add/edit/remove persisted. Signing initially rejected a participant with no ID. A browser-recorded synthetic ID enabled signing, and the future lease was eligible for cleanup. |
| P2-LS-02 | Renewal Options | Pass | A browser-created renewal was edited and declined on the signed synthetic Lease. The choice and notes remained in history and no successor Lease was generated. |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Pass | Saved the checklist and retained its supporting evidence on Demo A. The packaged release passed finalized correction and move-out comparison in a date-controlled workspace, including a check that no deposit deductions were created. |
| P2-LS-04 | `Void lease` Discovery & Execution | Pass | Carried from the prior report. Expense-seed release. Compared historical signed and Draft action menus. Browser voided the labeled draft and the Voided directory retained its record. |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Pass | Browser rejected incomplete allocation, then recorded a partial receipt and a multi-period split. Mark missed, clear missed, and void retained the reviewed expectation history. |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Pass | A check was scheduled, deposited and returned. Return voided the generated receipt, and replacement retained the predecessor ID. The replacement was voided for cleanup. |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Pass | Category correction blocked a missing reason. With a reason, the category and notes persisted. A $4.27 refund reduced the scoped reporting total by $4.27; voiding it restored the total. |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Pass | Approved the funded settlement, edited and deleted a draft credit, recorded partial and remainder refunds and completed the settlement. Added, edited and removed the expense-supported deduction and source. The companion synthetic deposit verified the void path separately. |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Pass | Created, edited, verified with a new receipt, verified with an existing receipt and rejected a separate owner report. Pending and rejected claims added no receipts. |
| P2-MT-01 | Edit Issue & Correct Reporter | Pass | A browser edit persisted, a missing reporter correction reason was rejected without changing attribution, and the confirmed staff correction kept the property, report time, and lifecycle state. |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Pass | Two quotes were recorded, one was withdrawn, the other assigned and ended. Direct assignment of an Avoid provider required an explicit checkbox and exception reason and preserved the separate assignment history. |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Pass | Browser journal entry persisted through the Start work and Return to open transitions. Earlier checks on this release verified appointment reschedule, cost context and void, and expense-link archive without voiding the Finance expense. |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Pass | Quick add produced an all-day Task; DST-skipped local time was rejected with the input intact, and the corrected timed Task stored the exact UTC instant. Directory filters and start, edit, cancel, reopen and delete were exercised. |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Pass | Carried from the prior report. Expense-seed release. Set waiting, verified it on Home, rescheduled, removed the follow-up date, and cleared waiting through the browser. Task stayed open throughout. |
| P2-TK-03 | Task Reminders | Pass | Carried from the prior report. Expense-seed release. On an unlinked synthetic task, both browser-time reminders displayed and were acknowledged and dismissed independently of Task status. |
| P2-TK-04 | Conversations Draft → Record → Correct | Pass | Browser created and edited a draft, recorded it and corrected its subject with a reason. The original was superseded and both records preserved the original occurrence time. |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Pass | Browser retained, imported evidence, corrected, dismissed, reopened and superseded labeled sources. The exact origin filter and Next and First with 26 matching records passed. |
| P2-FL-01 | Attach, Download & Archive Evidence | Pass | Carried from the prior report. Expense-seed release. Browser upload, metadata, exact downloaded bytes, and archive with reason were verified. The archived association and bytes remain in history. |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Pass | Three tabs loaded the same revision. Both first autosave and submission from an already saved stale draft returned the specific HTTP 409 and retained input. Explicit review showed the first tab’s saved title. Confirmation then allowed the second tab to save. The Settings conflict was verified in the previous pass. |

## Cleanup

- CLEANUP-RENT-DEPTH. Pass. The labeled lease, receipts and rent expectations are voided and retained only as history.
- CLEANUP-RENT-TENANT. Pass. Labeled rent fixture tenant archived.
- CLEANUP-RENT-PROPERTY. Pass. Labeled rent fixture property archived.
- CLEANUP-RENT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-DEPOSIT-ACCOUNT. Pass. Labeled settlement is terminal and unneeded receipts are voided.
- CLEANUP-DEPOSIT-EXPENSE. Pass. Voided the synthetic evidence expense.
- CLEANUP-DEPOSIT-LEASE. Pass. Voided the labeled future lease.
- CLEANUP-DEPOSIT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-DEPOSIT-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-DEPOSIT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-OWNER-REPORTS. Pass. Rejected pending synthetic claims and voided all synthetic receipts, expectations and the future lease.
- CLEANUP-REPORT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-REPORT-PROPERTY. Pass. Archived the synthetic property. The linked synthetic owner remains as historical identity because its audit relations prevent archiving.
- CLEANUP-REPORT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-LEASE-EVIDENCE. Pass. The labeled lease is historical and its evidence remains attached to the synthetic record.
- CLEANUP-LEASE-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-LEASE-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-LEASE-FORMS. Pass. Remaining unfinished forms: 1.
- CLEANUP-MAINTENANCE-TASK. Pass. The linked synthetic task is terminal.
- CLEANUP-MAINTENANCE-LINKED. Pass. The appointment and issue are cancelled. Test links remain as history on the labeled issue.
- CLEANUP-MAINTENANCE-LINKED-FORMS. Pass. Remaining forms: 1.
- CLEANUP-TASK-d2d453ff. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-TASK-1ce9a0b5. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-DEADLINE-RECOVERY. Pass. Remaining forms: 0.
- CLEANUP-DEPOSIT-ACCOUNT. Pass. Labeled settlement is terminal and unneeded receipts are voided.
- CLEANUP-DEPOSIT-LEASE. Pass. Voided the labeled future lease.
- CLEANUP-DEPOSIT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-DEPOSIT-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-DEPOSIT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-TASK-f2944d9a. Pass. The remaining labeled Task was cancelled for cleanup.
- CLEANUP-DEADLINE-RECOVERY. Pass. Remaining forms: 0.
- CLEANUP-DEPOSIT-ACCOUNT. Pass. Labeled settlement is terminal and unneeded receipts are voided.
- CLEANUP-DEPOSIT-EXPENSE. Pass. Voided the synthetic evidence expense.
- CLEANUP-DEPOSIT-LEASE. Pass. Voided the labeled future lease.
- CLEANUP-DEPOSIT-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-DEPOSIT-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-DEPOSIT-FORMS. Pass. Remaining forms: 0.
- CLEANUP-LEASE-EVIDENCE. Pass. The labeled lease is historical and its evidence remains attached to the synthetic record.
- CLEANUP-LEASE-TENANT. Pass. Archived the synthetic tenant.
- CLEANUP-LEASE-PROPERTY. Pass. Archived the synthetic property.
- CLEANUP-LEASE-FORMS. Pass. Remaining unfinished forms: 0.
- CLEANUP-MOVE-IN-EVIDENCE-FORM. Pass. Discarded 0 unfinished test evidence form after checking the exact inspection observation, labeled lease, and voided status.

```text
Forms 0 []
Final active property, tenant, and provider counts 14 12 20
```

## Open issues

### P3 Task detail rereads after deletion

1. On Demo A, create a synthetic task and complete the Start, Edit, Cancel, Reopen and Delete sequence from its record.
2. Watch the browser network during successful deletion.

**Expected result** The confirmed deletion closes the Task detail without further reads for that Task.

**Actual result** The checklist passed and the task was deleted. Background GET requests to `/api/tasks/{task_id}` and `/api/tasks/{task_id}/reminders` returned HTTP 404 after deletion and logged two console errors. The other synthetic task was cancelled. Cleanup left zero unfinished forms.

### P2 Intermittent Home readiness above five seconds

1. Open authenticated Demo A Home in a fresh Chromium context and check Calendar and appointments readiness.

**Expected result** The collection link appears within five seconds.

**Actual result** The full UI run reported 6.7 seconds for the Home collection-links case, including test navigation and assertions. The eight targeted samples had HTTP 200 on every Home read and a maximum of 1.86 seconds for link readiness. The serial sample confirms an improvement. The full-run duration leaves the timing tail open for further measurement.

## Earlier open items

The [previous report](live-interaction-test-results-2026-12-02-home-session.md#earlier-open-items) carries the Free Pilot AI restriction, earlier investigations and the baseline quote-withdrawal test conflict.
