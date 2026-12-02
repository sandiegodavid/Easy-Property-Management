# Demo A split-date seed and interaction verification

**Date** 2026-12-02 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Interaction checklist](interaction-test-plan.md) · [Previous results](live-interaction-test-results-2026-12-02-home-reporting.md) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Seed correction and release

Deployed `pilot0-20261202-20f97379-expense-seed` on GCP. Demo A retained the existing seeded workspace. The host seed script changed for future synthetic provisioning, and the dataset hash remained pinned. The previous container and seed script were retained for rollback.

| Artifact | SHA-256 |
| --- | --- |
| Operator image | `0aa59ca2b696d11b7b2de3a275dbe11a226bc2b423298367241bb4e53f867e91` |
| Release archive | `10ace3b43164cecca7461d7e75514e1d0ae993095ee53e59172e2c35380390a5` |
| Host seeder and image seed label | `b7173cd358d58fc2c634c75abb2e18bb086c519fec605d34c1e95d1b8dc28f5b` |
| Host dataset | `e7e28d2fb84d7c9ec8a7309061b7d191b51d08e783f3d50bc837e9ec6f34e8c5` |

Verified off-host backup `4894d2ec-4fa0-46c0-9704-02b63ebfa3c2` before restarting Demo A. The new container returned HTTP 200 from its internal readiness endpoint.

The original failure was `POST /api/expenses` HTTP 409 at `expense-owner_1-0` during a fresh split-date seed. The owner’s effective date was already December 2 while the seed’s Pacific date was December 1. The revised request uses the property’s effective local date. The same full-path test also exposed HTTP 409 `prepaid_check_likely_duplicate` when the office check deposit aligned with its seeded bank transfer. The check and deposit now use a date before that transfer.

| Seed instant (UTC) | Owner-paid date | Seed + identical journal replay + verifier |
| --- | --- | --- |
| 2026-12-01 20:00 | 2026-12-01 | Pass, 219 operations |
| 2026-12-02 06:00 | 2026-12-02 | Pass, 219 operations |
| 2026-12-02 21:00 | 2026-12-02 | Pass, 219 operations |
| 2027-01-01 06:00 | 2027-01-01 | Pass, 219 operations |

The ownership start was checked against the date on each recorded payment. The final GCP image passed a separate offline seed and replay with 219 operations and two evidence files on each pass, plus SQLite integrity and foreign-key checks. Ruff lint and formatting, 19 seed and provisioner tests, and all five pre-deployment container smoke checks passed.

## Live smoke checks

**5 passed in one serial run** in 46.4 seconds.

| ID | Workflow | Result |
| --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Pass |
| SMOKE-02 | Home dashboard, search and multi-source overview read parity | Pass |
| SMOKE-03 | Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Pass |
| SMOKE-04 | Financial ledger, reporting parity and logical storage accounting | Pass |
| SMOKE-05 | Maintenance issue, appointment scheduling, Home calendar and finish flow | Pass |

The post-cleanup serial rerun reported 5 pass, 0 fail, and 0 skipped.

## Full live UI suite

**60 passed, 0 failed, 0 skipped.** The suite ran against the new Demo A release before manual data creation.

| # | Area | Case | Result |
| ---: | --- | --- | --- |
| 1 | Home | home page shows the day heading, work queue tabs and actions | Pass |
| 2 | Home | day heading summarizes items needing action | Pass |
| 3 | Home | work queue tabs switch panels | Pass |
| 4 | Home | filters button discloses the home filter form | Pass |
| 5 | Home | side collections link to full collection views | Pass |
| 6 | Home | inventory summary links vacant and unknown occupancy | Pass |
| 7 | Home | recorded money shows metrics and the money period | Pass |
| 8 | Leasing | leasing directory lists the seeded signed leases | Pass |
| 9 | Leasing | lease status filter narrows the directory | Pass |
| 10 | Leasing | maple house lease shows terms and participants | Pass |
| 11 | Leasing | office lease cards read commercial | Pass |
| 12 | Leasing | lease detail links to its money records | Pass |
| 13 | Leasing | back to leasing returns to the directory | Pass |
| 14 | Leasing | create lease draft opens the lease workflow | Pass |
| 15 | Leasing | birch townhome lease detail shows its late-fee policy and paid assessment | Pass |
| 16 | Maintenance | maintenance directory lists the seeded active demo issues | Pass |
| 17 | Maintenance | issue cards show status, priority, category and property | Pass |
| 18 | Maintenance | category and priority filters narrow the issue list | Pass |
| 19 | Maintenance | status filter shows the empty state when nothing matches | Pass |
| 20 | Maintenance | opening an issue shows its quotes and returns to maintenance | Pass |
| 21 | Maintenance | owner concerns tab lists seeded concerns and filters to an empty state | Pass |
| 22 | Maintenance | report issue opens the maintenance create workflow | Pass |
| 23 | Money | money workspace shows its views and rent filters | Pass |
| 24 | Money | rent tab lists the seeded expectations | Pass |
| 25 | Money | payment status filter separates paid, partial, and unpaid rent | Pass |
| 26 | Money | birch townhome shows its rent expectations including unpaid current month | Pass |
| 27 | Money | willow house prepayment is a paid future expectation | Pass |
| 28 | Money | expenses tab lists the seeded paid expenses | Pass |
| 29 | Money | deposits tab lists the funded security deposits | Pass |
| 30 | Money | scheduled checks tab lists seeded checks across lifecycle states | Pass |
| 31 | Money | owner reports tab lists pending, verified, and rejected reports | Pass |
| 32 | Money | late fees tab lists paid and unpaid assessments and filters by payment status | Pass |
| 33 | Money | reporting tab shows late fees received from seeded payments | Pass |
| 34 | Owners | owners directory lists the seeded client owners | Pass |
| 35 | Owners | owner search filters by name | Pass |
| 36 | Owners | owner cards show related property counts and bounded previews | Pass |
| 37 | Owners | archived filter shows the empty directory state | Pass |
| 38 | Owners | ownership status filter keeps current owners in All | Pass |
| 39 | Owners | opening an owner and returning to the directory | Pass |
| 40 | Properties | properties directory lists the seeded demo portfolio | Pass |
| 41 | Properties | property search filters by name and address | Pass |
| 42 | Properties | portfolio status counts link to matching property filters | Pass |
| 43 | Properties | review status filter isolates the property needing status review | Pass |
| 44 | Properties | property cards disclose ownership shares and rental units | Pass |
| 45 | Properties | archived filter excludes seeded active properties and shows empty searches | Pass |
| 46 | Properties | opening a property and returning to the directory | Pass |
| 47 | Properties | create property opens the portfolio create workflow | Pass |
| 48 | Providers | providers directory lists the seeded demo providers | Pass |
| 49 | Providers | provider search filters by name | Pass |
| 50 | Providers | category filter shows the plumbing providers | Pass |
| 51 | Providers | provider cards show categories, services, areas and preference | Pass |
| 52 | Providers | empty search shows the no-providers state | Pass |
| 53 | Providers | opening a provider and returning to the directory | Pass |
| 54 | Providers | provider categories link opens the catalog | Pass |
| 55 | Tenants | tenant directory shows search controls and validates short searches | Pass |
| 56 | Tenants | tenant search finds a demo tenant by name | Pass |
| 57 | Tenants | tenant search matches every demo tenant | Pass |
| 58 | Tenants | tenant directory lists the full demo roster by default | Pass |
| 59 | Tenants | opening a tenant and returning to the directory | Pass |
| 60 | Tenants | tenant search shows the empty state for unknown names | Pass |

The post-cleanup full rerun recorded 60 pass, 0 fail, and 0 skipped.

## Manual checklist matrix

This is a cumulative 72-case matrix. This release fully closed 13 of the 49 previously partial cases. The remaining 36 are listed by batch below. Cases with earlier evidence are labeled accordingly. A pass requires browser verification of the applicable workflow steps. API-created test fixtures and API readbacks supported the browser checks.

**Cumulative results** 35 pass, 3 checklist mismatch, 33 partial, 1 blocked by plan.

| ID | Case | Cumulative result | Latest evidence and remaining scope |
| --- | --- | --- | --- |
| G-01 | Landing & Redirect | Pass | **Dec 1.** Root redirected to the canonical Home filters and showed hosted connection. |
| G-02 | Keyboard Shortcut & Search | Pass | **Dec 1.** Both shortcuts and complete search flow worked. |
| G-03 | Unfinished Forms / Draft Recovery | Pass | **Dec 1.** The labeled draft survived resume and was explicitly discarded. |
| G-04 | Theme Persistence | Pass | **Dec 1.** The persisted appearance survived reload. Original preferences are restored after S-02. |
| G-05 | Responsive Narrow Nav & Overflow | Pass | **Dec 1.** Drawer opened, navigated, closed, and fit at both widths. Desktop More was tested in S-02. |
| G-06 | Invalid Route Fallback | Pass | **Dec 1.** Both intentional 404s returned to Home. |
| H-01 | Filters & URL Sync | Pass | **Dec 1.** Maple House scope, both horizon changes, changed reporting end date and canonical defaults verified through browser URL. |
| H-02 | Manual Refresh | Pass | **Dec 2.** Both Home reads returned HTTP 200. The button stayed focused, blocked reactivation while in flight, then re-enabled. Selected tab, 90-day horizon and dates survived. |
| H-03 | Work Queue Sub-tabs & Expandable Cards | Checklist mismatch | Expense-seed release. The tabs and issue and payment links reached their exact record routes, and Back restored Home. The current action rows are direct links. The checklist’s expansion help and expandable rows are absent. [Full case](interaction-test-plan.md). |
| H-04 | Full Collection Drill-downs | Pass | **Dec 2.** Early Needs action opened a fresh 30-day collection without a stale cursor. Later all five collection links preserved the 30- and 90-day scopes and November dates. Back restored the scoped Home URL. |
| H-05 | Recorded Money & Inventory Links | Pass | **Dec 1.** Reporting scope and vacancy filter verified. |
| P-01 | Portfolio Filters & Quick Links | Checklist mismatch | Expense-seed release. Search, the five filter dimensions, four portfolio quick links, and the 14-property reset passed. The specified leasing-status popover is absent. [Full case](interaction-test-plan.md). |
| P-02 | Create Property (Validation + Happy Path) | Pass | **Dec 1.** Required fields kept the form open; the synthetic property was created and opened. Cleanup archives it. |
| P-03 | Property Detail Sub-tabs (all 8) | Pass | **Dec 1.** Initial browser verified all eight tabs on both seeded and synthetic properties, including Documents. This run confirmed Rent opens with the selected property and date range. The live automated suite also verified navigation back to the property directory. |
| P-04 | Units / Spaces CRUD | Partial | Carried from the previous release. **Dec 2.** Verified the two-suite office layout and rental-status controls. The current residential layouts are single-space. Suite edit and archive are tracked under P2-OF-01. [Full case](interaction-test-plan.md). |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Pass | Expense-seed release. Property name, secondary address and notes persisted. The browser changed synthetic ownership from 60/40 to 50/50, archived the property, and verified it appears only in Archived. |
| P-06 | Information Review / Coverage Flow | Pass | Expense-seed release. From the synthetic property overview, opened Maintenance information review, saved a review note, and returned to the same property. |
| O-01 | Directory Filters & Links | Pass | **Dec 1.** Search, all three filters, clear and concerns navigation verified. |
| O-02 | Owner Detail Sub-tabs (all 7) | Partial | Expense-seed release. All seven tabs rendered, four activity requests stayed scoped to current properties with Former selected, and View transactions carried the selected owner and both dates. The seeded owners have no former relationships. The combined former card and retained history check requires an appropriate fixture. [Full case](interaction-test-plan.md). |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Pass | Expense-seed release. A labeled owner attached to a synthetic property appeared in Owners. Browser contact add and edit persisted and were visible after return to Details. |
| T-01 | Default Roster and Search | Pass | **Dec 1.** Default roster, short-query validation, match, include-archived control and reset passed. |
| T-02 | Create Tenant (Validation + Happy Path) | Pass | Expense-seed release. Blank form did not create a record. Browser created a labeled tenant with an email and preference, and the detail and API showed both after reload. |
| T-03 | Edit Tenant, Contact Methods & Official ID | Pass | Expense-seed release. Updated the contact preference and added a synthetic driver’s-license suffix in the browser. Only the masked suffix was displayed after reload. |
| T-04 | Archive & Restore Tenant | Pass | **Dec 1.** Archived-only search visibility, restore and final archive verified. |
| L-01 | Lease List, Filter & Pagination | Partial | Expense-seed release. All six status options worked. The current fixture count was below the 25-row browser page limit. Signed lease was verified in the previous pass. [Full case](interaction-test-plan.md). |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Pass | Expense-seed release. Browser rejected an inverted date range, then created a draft linking the synthetic property and tenant. The draft edit persisted on reload. The same browser-created and edited draft was voided from Corrections and voiding and remained in the Voided directory. |
| L-03 | Lease Documents & Inspections | Partial | Carried from the previous release. **Dec 1.** Document and inspection entry points were visible. Attachment coverage is also tested in P2-FL-01. [Full case](interaction-test-plan.md). |
| L-04 | Inspection Templates | Pass | **Dec 2.** Browser template create, persisted edit and archive passed. The archived template was absent from the active list and Back returned to Leasing. |
| M-01 | `Rent` (`/money?tab=rent`) | Pass | **Dec 1.** Record status including Voided, all six timeliness values, dates and detail payment actions were exercised. The checklist allows inspecting payment actions when using the existing seed. The full UI suite verified paid, partial and unpaid filters and Birch's current rent. |
| M-02 | `Received rent` (`/money?tab=receipts`) | Partial | Carried from the previous release. **Dec 1.** Recorded and voided filters, date range and receipt detail passed. Synthetic receipt edit, replacement and void remain to be exercised. The automated suite verified the late-fee reporting source links. [Full case](interaction-test-plan.md). |
| M-03 | `Expenses` (`/money?tab=expenses`) | Partial | Expense-seed release. Record-state, paid-by, date, category and evidence filters updated the route; provider, payer and rental controls were present. The exact expense opened. The remaining advanced filter combinations were not exercised. [Full case](interaction-test-plan.md). |
| M-04 | `Deposits` (`/money?tab=deposits`) | Partial | Carried from the previous release. **Dec 1.** All settlement, deadline and balance filter options reached the URL, and More filters exposed the rental selector. Create and settlement writes remain unverified in the browser. The full UI suite verified funded deposit accounts. The isolated seed test verified all four settlement fixtures. [Full case](interaction-test-plan.md). |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Partial | Expense-seed release. Lifecycle and deposit eligibility states, the scoped rental, and the linked rent periods were exercised. Payer selection and synthetic check creation/void remain open. [Full case](interaction-test-plan.md). |
| M-06 | `Owner reports` (`/money?tab=reports`) | Partial | Expense-seed release. All three report statuses and both date bounds applied. The current reports directory has no More filters for evidence or linked receipts. Synthetic create/verify/reject is still open. [Full case](interaction-test-plan.md). |
| M-07 | `Expense categories` (`/money?tab=categories`) | Pass | **Dec 2.** Created, edited and archived a synthetic category in the browser. The detail retains archive history and exposes Restore. |
| M-08 | `Reporting` (`/money?tab=reporting`) | Pass | **Dec 1.** Home and Reporting expenses matched for the explicit November range. An inverted range displayed an alert. All three property states passed in the earlier browser run. |
| MT-01 | `Issues` Filters & `More filters` | Pass | Expense-seed release. All checklist issue filters applied, including the reported-date bounds. Clear filters restored the seeded Work directory. |
| MT-02 | Report Issue & Detail Lifecycle | Pass | Expense-seed release. Blank issue form was blocked. Browser creation, start and resolution succeeded, and the resolved issue retained its reason after reload. |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Partial | Carried from the previous release. **Dec 1.** Quote and appointment panels verified. Full cross-link and mutation lifecycle still needs coverage. SMOKE-05 scheduled and finished an appointment and checked Home parity. [Full case](interaction-test-plan.md). |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite verified seeded concerns and empty filtering. [Full case](interaction-test-plan.md). |
| PR-01 | Filters, `More filters` & Pagination | Partial | Carried from the previous release. **Dec 2.** Base and advanced provider filters and clear passed. All 20 fixtures fit on one page. No next-page control was available. [Full case](interaction-test-plan.md). |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. [Full case](interaction-test-plan.md). |
| PR-03 | Provider Categories Link & CRUD | Pass | **Dec 2.** Created and edited a browser-only synthetic category, archived it, verified its reason in the archive history, and restored the original active count. |
| S-01 | Appearance & Home Refresh | Pass | **Dec 1.** Appearance persistence covered by G-04. Browser refresh preference persisted and was restored. |
| S-02 | Navigation Order & Visibility | Pass | **Dec 1.** Reorder saved and Providers was accessible in desktop More. Exact initial preferences restored in cleanup. |
| S-03 | AI Assistance (`/settings/ai`) | Blocked by plan | **Dec 1.** HTTP 200 with the documented Free Pilot restriction. Model and draft mutations cannot run on this plan. |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Partial | Expense-seed release. Browser created an Office with two suites, then added, edited, archived and restored a third suite. The current tab is labeled Occupancy & availability. The checklist calls it Suites. Suite classification and the concern-filter handoff still need verification. [Full case](interaction-test-plan.md). |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Pass | Expense-seed release. Browser scheduled, rescheduled, replaced and cancelled a future suite occupancy. Current occupancy stayed unchanged and the scheduled panel disappeared. |
| P2-OW-01 | `Change ownership` & Share Validation | Partial | Carried from the previous release. **Dec 1.** Ownership change opened; the invalid and valid share submissions still need a purpose-built test owner. [Full case](interaction-test-plan.md). |
| P2-OW-02 | Primary Contact Switching & Removal | Partial | Prior coverage remains partial. This run stopped on `/parties`: locator.selectOption: Timeout 9000ms exceeded. Call log:   - waiting for getByLabel(/Contact type/) [Full case](interaction-test-plan.md). |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Partial | Carried from the previous release. **Dec 1.** Shared identity route resolved. Cross-role reuse remains unverified. [Full case](interaction-test-plan.md). |
| P2-PR-01 | Provider Sub-records Lifecycle | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. [Full case](interaction-test-plan.md). |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Partial | Carried from the previous release. **Dec 1.** Provider identification UI was accessed. Masking and assignment gate require a new synthetic provider. [Full case](interaction-test-plan.md). |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. [Full case](interaction-test-plan.md). |
| P2-LS-02 | Renewal Options | Partial | Carried from the previous release. **Dec 1.** Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. [Full case](interaction-test-plan.md). |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Partial | Carried from the previous release. **Dec 1.** Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. [Full case](interaction-test-plan.md). |
| P2-LS-04 | `Void lease` Discovery & Execution | Pass | Expense-seed release. Compared historical signed and Draft action menus. Browser voided the labeled draft and the Voided directory retained its record. |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. [Full case](interaction-test-plan.md). |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed deposit, return and replacement. [Full case](interaction-test-plan.md). |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Checklist mismatch | Expense-seed release. Expense notes edit persisted. A $4.27 refund reduced the scoped reporting total by $4.27; voiding it restored the total. The current notes-only editor does not expose the checklist’s broader context edits. [Full case](interaction-test-plan.md). |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise verified draft, approved and completed settlements. [Full case](interaction-test-plan.md). |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed verification and rejection for synthetic owner rent reports. [Full case](interaction-test-plan.md). |
| P2-MT-01 | Edit Issue & Correct Reporter | Partial | Carried from the previous release. **Dec 1.** Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. [Full case](interaction-test-plan.md). |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Partial | Carried from the previous release. **Dec 1.** Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. [Full case](interaction-test-plan.md). |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Partial | Carried from the previous release. **Dec 1.** Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. SMOKE-05 verified appointment scheduling and completion. [Full case](interaction-test-plan.md). |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Partial | Carried from the previous release. **Dec 1.** Browser create, start and edit completed. The API verified cancel and reopen. Timed deadlines, timezone and DST remain unverified. [Full case](interaction-test-plan.md). |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Pass | Expense-seed release. Set waiting, verified it on Home, rescheduled, removed the follow-up date, and cleared waiting through the browser. Task stayed open throughout. |
| P2-TK-03 | Task Reminders | Pass | Expense-seed release. On an unlinked synthetic task, both browser-time reminders displayed and were acknowledged and dismissed independently of Task status. |
| P2-TK-04 | Conversations Draft → Record → Correct | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. [Full case](interaction-test-plan.md). |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Partial | Carried from the previous release. **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. [Full case](interaction-test-plan.md). |
| P2-FL-01 | Attach, Download & Archive Evidence | Pass | Expense-seed release. Browser upload, metadata, exact downloaded bytes, and archive with reason were verified. The archived association and bytes remain in history. |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Partial | Prior coverage remains partial. This run stopped on `/tasks`: locator.click: Timeout 30000ms exceeded. Call log:   - waiting for getByRole('button', { name: 'Save task changes', exact: true }) [Full case](interaction-test-plan.md). |

### Cleanup

- CLEANUP-TENANT. Pass. Only the labeled synthetic tenant was archived.
- CLEANUP-ISSUE. Pass. Only the labeled issue was cancelled and its uploaded association was archived.
- CLEANUP-TASK. Pass. The labeled task and reminder history were retained under a cancelled task.
- CLEANUP-OFFICE. Pass. Only the labeled office was archived; its synthetic future occupancy was cancelled.
- CLEANUP-LEASING-TENANT. Pass. Only the labeled lease tenant was archived.
- CLEANUP-LEASING-PROPERTY. Pass. Only the labeled lease property was archived.
- CLEANUP-LEASE-DRAFT. Pass. Matched the unfinished draft to its uniquely labeled synthetic archived rental and discarded it. The recovery list is empty.
- CLEANUP-EXPENSE. Pass. Only the labeled expense and its active refund were voided as needed.
- CLEANUP-COVERAGE. Pass. Only the labeled review property was archived, retaining review history.
- CLEANUP-OWNER-PROPERTY. Pass. Synthetic owner property archived.
- CLEANUP-ISSUE-DRAFT. Pass. Discarded only the issue draft with the exact synthetic checklist title and description.
- CLEANUP-OWNER-IDENTITY. Pass. Closed the uniquely labeled synthetic ownership before archiving the owner. The property remains archived and ownership history is retained.
- CLEANUP-LEASE. Pass. Synthetic lease remains voided.
- CLEANUP-LEASE-TENANT. Pass. Synthetic lease tenant archived.
- CLEANUP-MAINTENANCE. Pass. Synthetic issue restored to a terminal state: resolved.
- CLEANUP-ISSUE-PROPERTY. Pass. The uniquely labeled property is archived.
- CLEANUP-TASK-CONFLICT. Pass. The uniquely labeled task is cancelled and both test drafts were removed.
- CLEANUP-LEASE. Pass. Only the labeled property’s synthetic lease is voided.
- CLEANUP-PROPERTY-EDIT. Pass. Synthetic property and owner are archived and recovery is empty.

```text
/home 200 no-store, no-transform selfScript=true beacon=false
/settings 200 no-store, no-transform selfScript=true beacon=false
/nonexistent-route 404 no-store, no-transform selfScript=true beacon=false
/properties/not-a-uuid/overview 404 no-store, no-transform selfScript=true beacon=false
Settings 200 ready
Unfinished forms 200 0
```

The authenticated API also confirmed 14 active properties, 12 active tenants, and 20 active providers.

### HTTP and console observations

- P2-CF-01. PUT `/api/operator/recovery/7b80ee1c-0a7d-486d-93df-44effc4a8baa` returned HTTP 409.
- P2-CF-01. Browser recorded Failed to load resource: the server responded with a status of 409 ().
- P2-CF-01. PUT `/api/operator/recovery/7ffb7c60-4b2f-4896-a3fc-427b53564c8a` returned HTTP 409.
- P2-CF-01. PUT `/api/operator/recovery/533e158d-b94b-4e27-a732-3cb7533b644c` returned HTTP 409.
- P2-OF-02. PUT `/api/spaces/00c673b4-55c4-4285-ab68-28108d50081e/occupancy/scheduled/16113b52-6df7-46d6-a9c8-cf4c66dec044/replace` returned HTTP 400.
- P2-OF-02. Browser recorded Failed to load resource: the server responded with a status of 400 ().

## Open findings

### Home action queue checklist mismatch

**Steps to reproduce**

1. Sign in to Demo A and open https://demo-a.epmdemo.xyz/home.
2. Switch between Needs action, Waiting, and Upcoming.
3. Inspect the Needs action panel for **How to expand items** and an expandable item.

**Expected result** H-03 specifies an expansion-help control and expandable cards with an in-card action.

**Actual result** The panel and exact issue and payment routes worked. The displayed action rows link directly to records. The specified help and expandable rows were absent. Home returned HTTP 200. No console error was recorded for this case.

**Cleanup** Read-only.

### Expense editing checklist mismatch

**Steps to reproduce**

1. Open an active synthetic expense in `/money?record=expense&id=<synthetic-id>`.
2. Open its edit action and inspect the available fields.
3. Save a notes change, then record and void a refund while comparing the same property and date range in `/api/money/properties`.

**Expected result** P2-MN-03 specifies an expense-context editor and matching Reporting changes for recorded and voided refunds.

**Actual result** The active expense offers Edit expense notes, with Notes as the only editable field. The notes change persisted. A $4.27 refund reduced the report’s net recorded expenses by exactly $4.27, and voiding the refund restored the total. The successful reporting reads returned HTTP 200 and no browser errors were observed.

**Cleanup** The labeled expense and refund were voided.

### Portfolio leasing-status help

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/properties.
2. Locate the Leasing status filter and look for **About leasing status**.
3. Change the status and clear the filters.

**Expected result** P-01 specifies a help popover beside the leasing-status control.

**Actual result** Properties returned HTTP 200. The filter worked, and Clear filters restored 14 active properties. The named help popover was absent. No browser error was recorded.

**Cleanup** Read-only.

### Owner-report filter controls

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/money?tab=reports.
2. Change Report status and both received dates.
3. Look for More filters and its evidence and linked receipt fields.

**Expected result** M-06 specifies evidence and linked receipt filtering in More filters.

**Actual result** The directory returned HTTP 200. Status and date filtering worked. The page had no More filters control, and no browser error was recorded.

**Cleanup** Read-only.

### Office suite navigation label

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/properties and select an Office with multiple suites.
2. Check the tab for recorded occupancy and suite details.

**Expected result** The checklist names a Suites tab.

**Actual result** The tab is labeled Occupancy & availability. The separate Suites section on Property setup supports adding, editing, archiving, and restoring suites. All browser operations in this attempt completed without a first-party HTTP or console error before the outdated tab assertion stopped the remaining steps.

**Cleanup** The labeled Office was archived.

### Shared task draft prevents the stale-record test from reaching submission

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/tasks and create a labeled synthetic task.
2. Open Edit for that task in two tabs and make distinct changes.
3. Save the first tab. Check whether the second offers the stale-record review and preserves its edits.

**Expected result** The stale tab retains its changes and presents the record revision conflict with a source review action.

**Actual result** Autosave sent a PUT to `/api/operator/recovery/{draft_id}` and received HTTP 409. The second tab no longer exposed the expected Save task changes action. The browser logged the failed request. This run verified a draft-level conflict but could not verify the record-level review or all retained-input steps.

**Cleanup** The synthetic task was cancelled and its recovery entries were discarded.

### Remaining workflow verification

Cases below require the remaining browser steps from the interaction plan, an updated fixture, or a decision on the checklist mismatches. This pass left the Free Pilot AI restriction in place.

| Batch | Cases still open |
| --- | --- |
| Home and portfolio | H-03, P-01, P-04, O-02, P2-OF-01, P2-OW-01, P2-OW-02, P2-OW-03 |
| Providers and leasing | L-01, L-03, PR-01, PR-02, P2-PR-01, P2-PR-02, P2-LS-01, P2-LS-02, P2-LS-03 |
| Money | M-02, M-03, M-04, M-05, M-06, P2-MN-01, P2-MN-02, P2-MN-03, P2-MN-04, P2-MN-05 |
| Maintenance and work | MT-03, MT-04, P2-MT-01, P2-MT-02, P2-MT-03, P2-TK-01, P2-TK-04, P2-TK-05, P2-CF-01 |

### Supplemental local browser coverage

An exploratory local run of legacy interaction specs was stopped after 70 completed cases. It recorded 44 passes and 26 failures, including older form selectors such as the Intake `Occurred at utc (required)` label. These are separate from the full live UI suite. Local passes did not close hosted manual rows.

Additional December 2 diagnostics are in the [previous open findings](live-interaction-test-results-2026-12-02-home-reporting.md#open-findings). The owner-paid expense and subsequent office check collision are resolved by this release. The one-off Lease directory 422 and earlier Providers transport timeouts remain unclassified.
