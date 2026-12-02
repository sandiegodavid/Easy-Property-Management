# Demo A seed parity and interaction verification

**Dates** 2026-12-01 and 2026-12-02 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Interaction checklist](interaction-test-plan.md) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Release and seed comparison

Deployed `pilot0-20261201-7c873f0b-seed-parity` on GCP after verifying off-host point `0f7c770b-a8d7-4395-9864-296574914309`. The Operator reached internal readiness HTTP 200. Demo A kept its existing seeded workspace and history. The previous container was retained for rollback.

| Artifact | Identifier |
| --- | --- |
| Operator image | `sha256:fc11bc8cde53f9108bf4811328bdabaaee7b4f6592193eafbef7938546c1240e` |
| Operator source SHA-256 | `795abbe64752b46b007025b3bb1fca889841798a417a52c712fd2fe5d57f7cfc` |
| Offline build archive SHA-256 | `3ae9fc44d3a9e5be7947613a425c1ba94cd6f61863baabeeba5fe33222011b83` |
| Host dataset SHA-256 | `e7e28d2fb84d7c9ec8a7309061b7d191b51d08e783f3d50bc837e9ec6f34e8c5` |
| Host seeder SHA-256 | `5ece660b2e549ad40c78af69520913de07fe096e07c9729eb2feee310ba904ee` |

The CLI, hosted provisioning, and hosted local-test harness now call one seed sequence. The offline ASGI adapter handles attachment uploads. Retry retains the initial seed date and reuses the original operation journal. Due-today rent and replacement-check fixtures now handle Pacific/Eastern date boundaries, and current owner concerns use the actual recorded timestamp.

The local CLI generated 219 journal entries. The exact Operator image independently generated and replayed the same 219 operations in an isolated, network-disabled GCP workspace. Both runs confirmed 14 properties, 15 spaces, 9 leases, 12 tenants, 20 providers, 40 expenses, 4 deposit settlements, 6 prepaid checks, 3 owner rent reports, 2 owner concerns, and two evidence files. SQLite integrity and foreign keys passed on both runs. The 17 local provisioning and seed tests, Ruff checks, and wizard shell syntax check passed. The current seed assets were published to the host. Admission catalog image qualification remains outside this Demo A rollout.

## Live smoke checks

The first serial run ended at an authenticated reporting HTTP 503 in SMOKE-04, before any expense mutation. The harness skipped SMOKE-05 in that run. Each check then passed separately. The final serial run passed all five checks, including the suite's HTTP, console, and workflow-observability assertions. Rollout remained scoped to Demo A. A second serial rerun after manual cleanup passed all five checks in 45 seconds.

| ID | Workflow | Initial serial run | Individual reruns | Final serial run |
| --- | --- | --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Pass | Pass | Pass |
| SMOKE-02 | Home dashboard, search and multi-source overview read parity | Pass | Pass | Pass |
| SMOKE-03 | Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Pass | Pass | Pass |
| SMOKE-04 | Financial ledger, reporting parity and logical storage accounting | Fail | Pass | Pass |
| SMOKE-05 | Maintenance issue, appointment scheduling, Home calendar and finish flow | Skipped | Pass | Pass |

## Full live UI suite

**Initial full run** 60 passed, 0 failed, 0 skipped in 1.5 minutes.

**Post-cleanup run with the original assertions** 59 passed, 1 failed, 0 skipped. The archived Properties assertion expected an empty directory. The browser correctly showed one archived synthetic property created by the checklist. The active portfolio still contained all 14 seeded properties. The revised test verifies that seeded active properties stay out of the archived view and an unmatched search renders the empty state. The test-only adjustment leaves the deployed Operator pin unchanged.

**Run with the revised archive assertion** 58 passed and 2 failed. The revised Properties case passed. Both failures were browser transport timeouts during `GET /providers` with no HTTP status.

**Final run on the deployed image** 60 passed on the first attempt, 0 failed, 0 passed on retry, 0 skipped. The focused archive test, npm lint, formatting and full frontend typechecking also passed.

| # | Area | Check | Result |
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

## Manual checklist matrix

The 72-row checklist was reconciled against the live browser run. Partial rows identify available evidence and outstanding work. Follow-up rows record interrupted browser steps that need a revised locator, test fixture, or product investigation. The phase 2 workflow mutations and Free Pilot AI restrictions below keep the checklist open.

**Results** 17 pass, 1 checklist mismatch, 52 partial, 1 follow-up needed, 1 blocked by plan.

| ID | Checklist item | Result | Evidence and remaining coverage |
| --- | --- | --- | --- |
| G-01 | Landing & Redirect | Pass | Root redirected to the canonical Home filters and showed hosted connection. |
| G-02 | Keyboard Shortcut & Search | Pass | Both shortcuts and complete search flow worked. |
| G-03 | Unfinished Forms / Draft Recovery | Pass | The labeled draft survived resume and was explicitly discarded. |
| G-04 | Theme Persistence | Pass | The persisted appearance survived reload. Original preferences are restored after S-02. |
| G-05 | Responsive Narrow Nav & Overflow | Pass | Drawer opened, navigated, closed, and fit at both widths. Desktop More was tested in S-02. |
| G-06 | Invalid Route Fallback | Pass | Both intentional 404s returned to Home. |
| H-01 | Filters & URL Sync | Pass | Maple House scope, both horizon changes, changed reporting end date and canonical defaults verified through browser URL. |
| H-02 | Manual Refresh | Checklist mismatch | Healthy Home rendered without the manual Refresh button specified by the checklist. See the finding below. |
| H-03 | Work Queue Sub-tabs & Expandable Cards | Partial | Queue tabs and Review issue navigation worked; other actions remain unverified. |
| H-04 | Full Collection Drill-downs | Follow-up needed | Browser step stopped on `/home/collections/needs_action`. expect(page).toHaveURL(expected) failed  Expected pattern: /\/home\/collections\/needs_action.*horizonDays=30/ Received string:  /home/collections/needs_action Timeout: 5000ms  Call log:   - Expect "toHaveURL" with timeout 5000ms |
| H-05 | Recorded Money & Inventory Links | Pass | Reporting scope and vacancy filter verified. |
| P-01 | Portfolio Filters & Quick Links | Partial | Search, five portfolio filter controls, URL sync and restored 14-property baseline passed. Popover and quick links were covered in part by the demo suite. |
| P-02 | Create Property (Validation + Happy Path) | Pass | Required fields kept the form open; the synthetic property was created and opened. Cleanup archives it. |
| P-03 | Property Detail Sub-tabs (all 8) | Pass | Initial browser verified all eight tabs on both seeded and synthetic properties, including Documents. This run confirmed Rent opens with the selected property and date range. The live automated suite also verified navigation back to the property directory. |
| P-04 | Units / Spaces CRUD | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Partial | The synthetic property archive persisted and was visible only under Archived. Property and ownership editing remain open. |
| P-06 | Information Review / Coverage Flow | Partial | Coverage navigation reached the owning area. Existing seed review records were left intact. |
| O-01 | Directory Filters & Links | Pass | Search, all three filters, clear and concerns navigation verified. |
| O-02 | Owner Detail Sub-tabs (all 7) | Partial | All seven tabs and date handoff verified. Former ownership history was not exercised. |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| T-01 | Default Roster and Search | Pass | Default roster, short-query validation, match, include-archived control and reset passed. |
| T-02 | Create Tenant (Validation + Happy Path) | Partial | Required input was checked, a synthetic tenant was created, and its detail opened. Contact method entry is separate. SMOKE-03 verified tenant form submission, contact data and lifecycle cleanup. |
| T-03 | Edit Tenant, Contact Methods & Official ID | Partial | Tenant preferences persisted after reloading. Contact changes and official ID entry remain unverified. |
| T-04 | Archive & Restore Tenant | Pass | Archived-only search visibility, restore and final archive verified. |
| L-01 | Lease List, Filter & Pagination | Partial | Six status selections and signed-lease detail worked. Multi-page navigation remains unverified. |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. SMOKE-03 created and voided a synthetic lease draft, and verified the active lease count afterward. |
| L-03 | Lease Documents & Inspections | Partial | Document and inspection entry points were visible. Attachment coverage is also tested in P2-FL-01. |
| L-04 | Inspection Templates | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| M-01 | `Rent` (`/money?tab=rent`) | Pass | Record status including Voided, all six timeliness values, dates and detail payment actions were exercised. The checklist allows inspecting payment actions when using the existing seed. The full UI suite verified paid, partial and unpaid filters and Birch's current rent. |
| M-02 | `Received rent` (`/money?tab=receipts`) | Partial | Recorded and voided filters, date range and receipt detail passed. Synthetic receipt edit, replacement and void remain to be exercised. The automated suite verified the late-fee reporting source links. |
| M-03 | `Expenses` (`/money?tab=expenses`) | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. SMOKE-04 verified recording and voiding a paid expense and exact reporting delta. |
| M-04 | `Deposits` (`/money?tab=deposits`) | Partial | All settlement, deadline and balance filter options reached the URL, and More filters exposed the rental selector. Create and settlement writes remain unverified in the browser. The full UI suite verified funded deposit accounts. The isolated seed test verified all four settlement fixtures. |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite confirmed the seeded check lifecycle states. |
| M-06 | `Owner reports` (`/money?tab=reports`) | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite checked pending, verified and rejected report states. |
| M-07 | `Expense categories` (`/money?tab=categories`) | Partial | Browser created and edited the synthetic category. The authenticated API archived it and verified the archived state. The browser archive and restore controls remain unverified. |
| M-08 | `Reporting` (`/money?tab=reporting`) | Pass | Home and Reporting expenses matched for the explicit November range. An inverted range displayed an alert. All three property states passed in the earlier browser run. |
| MT-01 | `Issues` Filters & `More filters` | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite covered status, category and priority filtering. |
| MT-02 | Report Issue & Detail Lifecycle | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. SMOKE-05 reported and cancelled a synthetic issue. |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Partial | Quote and appointment panels verified. Full cross-link and mutation lifecycle still needs coverage. SMOKE-05 scheduled and finished an appointment and checked Home parity. |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite verified seeded concerns and empty filtering. |
| PR-01 | Filters, `More filters` & Pagination | Partial | Provider search, clear, and More filters controls verified. Preference/assignment combination and pagination remain unverified. The full UI suite additionally verified category, empty-result search and directory records. |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| PR-03 | Provider Categories Link & CRUD | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| S-01 | Appearance & Home Refresh | Pass | Appearance persistence covered by G-04. Browser refresh preference persisted and was restored. |
| S-02 | Navigation Order & Visibility | Pass | Reorder saved and Providers was accessible in desktop More. Exact initial preferences restored in cleanup. |
| S-03 | AI Assistance (`/settings/ai`) | Blocked by plan | HTTP 200 with the documented Free Pilot restriction. Model and draft mutations cannot run on this plan. |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Partial | The seeded two-suite property opened. The schedule/reschedule/replace/cancel sequence remains unverified. |
| P2-OW-01 | `Change ownership` & Share Validation | Partial | Ownership change opened; the invalid and valid share submissions still need a purpose-built test owner. |
| P2-OW-02 | Primary Contact Switching & Removal | Partial | Contact detail UI rendered. Primary switching and deletion still need a synthetic contact. |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Partial | Shared identity route resolved. Cross-role reuse remains unverified. |
| P2-PR-01 | Provider Sub-records Lifecycle | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Partial | Provider identification UI was accessed. Masking and assignment gate require a new synthetic provider. |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-LS-02 | Renewal Options | Partial | Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Partial | Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. |
| P2-LS-04 | `Void lease` Discovery & Execution | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. SMOKE-03 executed and verified Void lease on a draft. |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed deposit, return and replacement. |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise verified draft, approved and completed settlements. |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed verification and rejection for synthetic owner rent reports. |
| P2-MT-01 | Edit Issue & Correct Reporter | Partial | Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Partial | Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Partial | Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. SMOKE-05 verified appointment scheduling and completion. |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Partial | Browser create, start and edit completed. The API verified cancel and reopen. Timed deadlines, timezone and DST remain unverified. |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Partial | The browser saved waiting context and Home displayed the test task. Reschedule, remove date and clear passed via authenticated API. |
| P2-TK-03 | Task Reminders | Partial | Two browser reminder creations succeeded. Separate acknowledgement and dismissal passed via API without moving the task status. |
| P2-TK-04 | Conversations Draft → Record → Correct | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Partial | Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-FL-01 | Attach, Download & Archive Evidence | Partial | Browser uploaded and verified exact downloaded bytes. API archived the association and verified the issue stayed cancelled. Browser archive submission remains unverified. |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Partial | Settings returned the expected revision 409 and preserved the second tab's changes. Record-edit conflict still needs coverage. |

### Cleanup evidence

- Restore the exact initial server preferences — Pass. Original appearance, visibility and ordering verified.
- Archive only the property created by this run — Pass. Synthetic property archived.
- Archive only the tenant created by this run — Pass. Synthetic tenant archived.
- Cancel only the evidence fixture created in this run — Pass. Synthetic evidence issue cancelled.
- Archive only the synthetic expense category — Pass. Expense category is archived. Creation and edit were executed in the browser, and archive was confirmed through the API.
- Delete the reopened synthetic task and verify its absence — Pass. Delete returned HTTP 200 for the reopened test-owned task. Active list excludes the fixture.
- Remove only the two test-owned recovery rows via the browser — Pass. Both category forms were discarded through the browser. Recovery returned zero.
- Finish cleanup of the separate time-zone test fixture — Pass. Finished as cancelled test history with no active waiting context.

Final post-smoke verification

```text
/home 200 no-store, no-transform selfScript=true beacon=false
/settings 200 no-store, no-transform selfScript=true beacon=false
/nonexistent-route 404 no-store, no-transform selfScript=true beacon=false
/properties/not-a-uuid/overview 404 no-store, no-transform selfScript=true beacon=false
Settings 200 ready
Unfinished forms 200 0
```

### HTTP and browser observations

The 404s in G-06, the revision 409 in P2-CF-01 and the invalid-range 422 in M-08 were expected. The Lease directory 422 in P2-MN-01 is tracked below.

- G-06. Browser console. Failed to load resource: the server responded with a status of 404 ()
- G-06. GET /nonexistent-route returned 404.
- G-06. GET /properties/not-a-uuid/overview returned 404.
- P2-CF-01. Browser console. Failed to load resource: the server responded with a status of 409 ()
- P2-CF-01. PUT /api/operator/preferences returned 409.
- P2-MN-01. Browser console. Failed to load resource: the server responded with a status of 422 ()
- P2-MN-01. GET /api/leases/directory returned 422.

## Open findings

### Intermittent 503 on an authenticated business read

**Steps to reproduce**

1. Sign in to Demo A and start the serial hosted smoke suite.
2. After SMOKE-03, inspect the initial reporting request in SMOKE-04 under an existing session.
3. Request https://demo-a.epmdemo.xyz/api/money/properties with the same-day range and `propertyState=all`.

**Expected result** The reporting read returns HTTP 200 and the expense workflow starts.

**Actual result** The first pass returned HTTP 503 and code `hosted_session_unavailable` from the authenticated business endpoint. SMOKE-04 stopped before writing an expense. SMOKE-04 passed when rerun individually. The Settings and Session fixes cover their own authorization reads. The cause of this reporting response was not independently verified.

**Cleanup** The failed attempt was read-only. The individual smoke completed its expense void and parity check.

### Home collection horizon

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/home in an authenticated browser.
2. Open Filters and select 30 days for Upcoming horizon. Verify the URL contains `horizonDays=30`.
3. Click View all Needs action as soon as the attention queue is available.

**Expected result** The collection receives the selected horizon and reporting period, as specified in H-04.

**Actual result** The browser sent the collection request at `/api/operator/home/items` with `horizonDays=7` and navigated to `/home/collections/needs_action?horizonDays=7`. The read was HTTP 200. The link retained both reporting dates. The independent `GET /api/operator/home/attention` returned HTTP 200 without a horizon parameter. The same link mismatch was observed during two browser checks. The probe verified the control while early attention was visible. The loaded full view and the other collection links need explicit scope coverage.

**Cleanup** Read-only. No console exception was recorded for H-04.

### Home manual refresh control

**Steps to reproduce**

1. Open https://demo-a.epmdemo.xyz/home with a valid session.
2. Wait for Recorded money and the work queue to render.
3. Look for the `Refresh` button in the page heading and verify the H-02 loading behavior.

**Expected result** The interaction checklist specifies a manual refresh button with an in-flight disabled state.

**Actual result** Home returned HTTP 200 and showed Filters and Tasks. No manual Refresh button was present and no HTTP or console error was associated with that assertion. The implemented Home refresh is automatic. Reconcile H-02 with the owning Home design.

**Cleanup** Read-only.

### First-of-month standalone seed verifier

**Steps to reproduce**

1. Run the current CLI seed in a new, empty local demo workspace on the first day of the month, before the Birch property enters its next day.
2. Run `application/demo/verify.py` against the resulting workspace.
3. Inspect the result of `GET /api/rent-expectations?timelinessStatus=late`.

**Expected result** The verifier either checks a deterministic overdue fixture or evaluates the timing state for the fixture's effective local date.

**Actual result** The API read returned HTTP 200 with zero late expectations. The verifier raised `Expected at least one unpaid late rent, found 0`. The isolated seed and its replay each completed all 219 operations. This verifier issue is tracked independently of the hosted workflow parity change.

**Cleanup** Isolated local workspace. Demo A data was unaffected.

### Intermittent Providers page transport timeout

**Steps to reproduce**

1. Run the authenticated full UI suite against the deployed Demo A image.
2. Run the two browser cases that open https://demo-a.epmdemo.xyz/providers for detail navigation and the category catalog.

**Expected result** The page navigation completes and both actions can be tested.

**Actual result** Both navigations failed at `page.goto` with Chromium `net::ERR_TIMED_OUT`, after 29.4 and 26.3 seconds. The browser received no HTTP status. The same cases both passed on the first full run and on the earlier post-cleanup run. The failure was read-only. We did not determine whether the transport interruption originated on the client, edge, or host.

**Cleanup** Read-only. Subsequent authenticated Home and Settings requests returned HTTP 200. A direct authenticated probe returned HTTP 200 for `/providers`, `/api/providers`, and `/settings/provider-categories` in 134, 108, and 88 milliseconds respectively.

### Lease directory response during a manual route change

The browser recorded one HTTP 422 from `GET /api/leases/directory` plus its matching console resource error while transitioning from Leasing to `/money?tab=rent` during P2-MN-01. The rent UI loaded. The test saved the endpoint path and status. The triggering query and consistent reproduction remain open. The full Leasing suite and live canary passed. The observation was read-only.

### Checklist coverage and enabled AI plan

The unfinished mutations and validation steps are recorded per row above and are tracked in the remediation plan. To reproduce the plan restriction, open https://demo-a.epmdemo.xyz/settings/ai. The page returned HTTP 200 and displayed the Free Pilot restriction. The full AI preferences, model and draft lifecycle require an enabled test workspace. This observation was read-only.
