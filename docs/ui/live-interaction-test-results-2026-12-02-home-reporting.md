# Demo A Home, Reporting, and seed verifier verification

**Date** 2026-12-02 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
[Interaction checklist](interaction-test-plan.md) · [Previous result](live-interaction-test-results-2026-12-01-seed-parity.md) · [Remediation plan](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md)

## Release and local validation

The candidate is `pilot0-20261202-20f97379-home-reporting`, built offline on GCP against the existing pinned dependencies and schemas. Demo A retains its current workspace and seed assets. The standalone seed verifier is a developer tool.

| Artifact | SHA-256 |
| --- | --- |
| Operator image | `e37955d5c5ce0805b48980559e3596a04a7365e8ac4f5a665f5c7c6eaa774cfd` |
| Operator source | `ad5fe9f505df91c56030854d549492759457dde51c3c40120ab8c7de8026c2d2` |
| Offline build archive | `48fc82ac1119cba0021bacd521c39e60e5a249d5ca200aa96d7a039521682667` |

Off-host backup `93a7bfc6-d2e9-4acd-baf4-695873d0b27c` was verified healthy before the activation. The backup runner reported a clean protection state before the replacement.

| Validation | Result |
| --- | --- |
| Home browser regression | 10 passed. Early attention kept 30-day scope with a fresh collection, and Refresh preserved focus, tab and input across both reads. |
| Hosted access tests | 31 passed. A first Reporting read renewed signed authority at the revocation deadline. A warm read reused it. Expired write authority and genuine provider unavailability still returned 503. |
| First property-local day | Complete fresh CLI seed and verifier passed at 2026-12-01 20:00 UTC. The zero late-rent count was accepted because the fixture was due. |
| Second property-local day | Complete fresh CLI seed and verifier passed at 2026-12-02 21:00 UTC, with one late rent. |
| Cross-zone verifier | An existing December 1 seed verified at 2026-12-02 06:00 UTC while local dates differed. The open fresh-seeding issue below is independent. |
| Build and lint | Ruff lint and format, npm lint, format and typecheck, reproducible contracts, and production bundles passed. |
| Local container smoke | All five passed in one run. |

## Live smoke checks

**5 passed in one serial run.** The serving image reached internal readiness HTTP 200.

| Check | Workflow | Result |
| --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Pass |
| SMOKE-02 | Home dashboard, search and multi-source overview read parity | Pass |
| SMOKE-03 | Tenant draft recovery lease, CRUD, draft lease create/void and cleanup | Pass |
| SMOKE-04 | Financial ledger, reporting parity and logical storage accounting | Pass |
| SMOKE-05 | Maintenance issue, appointment scheduling, Home calendar and finish flow | Pass |

At the recorded signed observation deadline 2026-12-02T12:33:42.216Z, the first request to `/api/money/properties?fromOn=2026-12-01&throughOn=2026-12-02&propertyState=all` returned HTTP 200. The subsequent session read returned HTTP 200. The same session ID was retained and its signed deadline advanced.

## Full live UI suite

**60 passed, 0 failed, 0 skipped.** The run used the new Demo A image and dedicated browser session.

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

## Manual checklist matrix

The cumulative matrix labels the observed release date for each case. The December 2 pass focused on the named fixes and outstanding checklist interactions. Only rows with complete applicable steps count as passes.

**Results** 22 pass, 49 partial, 1 blocked by plan.

| ID | Case | Status | Evidence |
| --- | --- | --- | --- |
| G-01 | Landing & Redirect | Pass | **Dec 1.** Root redirected to the canonical Home filters and showed hosted connection. |
| G-02 | Keyboard Shortcut & Search | Pass | **Dec 1.** Both shortcuts and complete search flow worked. |
| G-03 | Unfinished Forms / Draft Recovery | Pass | **Dec 1.** The labeled draft survived resume and was explicitly discarded. |
| G-04 | Theme Persistence | Pass | **Dec 1.** The persisted appearance survived reload. Original preferences are restored after S-02. |
| G-05 | Responsive Narrow Nav & Overflow | Pass | **Dec 1.** Drawer opened, navigated, closed, and fit at both widths. Desktop More was tested in S-02. |
| G-06 | Invalid Route Fallback | Pass | **Dec 1.** Both intentional 404s returned to Home. |
| H-01 | Filters & URL Sync | Pass | **Dec 1.** Maple House scope, both horizon changes, changed reporting end date and canonical defaults verified through browser URL. |
| H-02 | Manual Refresh | Pass | **Dec 2.** Both Home reads returned HTTP 200. The button stayed focused, blocked reactivation while in flight, then re-enabled. Selected tab, 90-day horizon and dates survived. |
| H-03 | Work Queue Sub-tabs & Expandable Cards | Partial | **Dec 1.** Queue tabs and Review issue navigation worked; other actions remain unverified. |
| H-04 | Full Collection Drill-downs | Pass | **Dec 2.** Early Needs action opened a fresh 30-day collection without a stale cursor. Later all five collection links preserved the 30- and 90-day scopes and November dates. Back restored the scoped Home URL. |
| H-05 | Recorded Money & Inventory Links | Pass | **Dec 1.** Reporting scope and vacancy filter verified. |
| P-01 | Portfolio Filters & Quick Links | Partial | **Dec 2.** Name/address search, all five filters, four status links and reset passed. The legacy About leasing status popover is absent from the current directory. |
| P-02 | Create Property (Validation + Happy Path) | Pass | **Dec 1.** Required fields kept the form open; the synthetic property was created and opened. Cleanup archives it. |
| P-03 | Property Detail Sub-tabs (all 8) | Pass | **Dec 1.** Initial browser verified all eight tabs on both seeded and synthetic properties, including Documents. This run confirmed Rent opens with the selected property and date range. The live automated suite also verified navigation back to the property directory. |
| P-04 | Units / Spaces CRUD | Partial | **Dec 2.** Verified the two-suite office layout and rental-status controls. The current residential layouts are single-space. Suite edit and archive are tracked under P2-OF-01. |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Partial | **Dec 1.** The synthetic property archive persisted and was visible only under Archived. Property and ownership editing remain open. |
| P-06 | Information Review / Coverage Flow | Partial | **Dec 1.** Coverage navigation reached the owning area. Existing seed review records were left intact. |
| O-01 | Directory Filters & Links | Pass | **Dec 1.** Search, all three filters, clear and concerns navigation verified. |
| O-02 | Owner Detail Sub-tabs (all 7) | Partial | **Dec 1.** All seven tabs and date handoff verified. Former ownership history was not exercised. |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| T-01 | Default Roster and Search | Pass | **Dec 1.** Default roster, short-query validation, match, include-archived control and reset passed. |
| T-02 | Create Tenant (Validation + Happy Path) | Partial | **Dec 1.** Required input was checked, a synthetic tenant was created, and its detail opened. Contact method entry is separate. SMOKE-03 verified tenant form submission, contact data and lifecycle cleanup. |
| T-03 | Edit Tenant, Contact Methods & Official ID | Partial | **Dec 1.** Tenant preferences persisted after reloading. Contact changes and official ID entry remain unverified. |
| T-04 | Archive & Restore Tenant | Pass | **Dec 1.** Archived-only search visibility, restore and final archive verified. |
| L-01 | Lease List, Filter & Pagination | Partial | **Dec 1.** Six status selections and signed-lease detail worked. Multi-page navigation remains unverified. |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. SMOKE-03 created and voided a synthetic lease draft, and verified the active lease count afterward. |
| L-03 | Lease Documents & Inspections | Partial | **Dec 1.** Document and inspection entry points were visible. Attachment coverage is also tested in P2-FL-01. |
| L-04 | Inspection Templates | Pass | **Dec 2.** Browser template create, persisted edit and archive passed. The archived template was absent from the active list and Back returned to Leasing. |
| M-01 | `Rent` (`/money?tab=rent`) | Pass | **Dec 1.** Record status including Voided, all six timeliness values, dates and detail payment actions were exercised. The checklist allows inspecting payment actions when using the existing seed. The full UI suite verified paid, partial and unpaid filters and Birch's current rent. |
| M-02 | `Received rent` (`/money?tab=receipts`) | Partial | **Dec 1.** Recorded and voided filters, date range and receipt detail passed. Synthetic receipt edit, replacement and void remain to be exercised. The automated suite verified the late-fee reporting source links. |
| M-03 | `Expenses` (`/money?tab=expenses`) | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. SMOKE-04 verified recording and voiding a paid expense and exact reporting delta. |
| M-04 | `Deposits` (`/money?tab=deposits`) | Partial | **Dec 1.** All settlement, deadline and balance filter options reached the URL, and More filters exposed the rental selector. Create and settlement writes remain unverified in the browser. The full UI suite verified funded deposit accounts. The isolated seed test verified all four settlement fixtures. |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite confirmed the seeded check lifecycle states. |
| M-06 | `Owner reports` (`/money?tab=reports`) | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite checked pending, verified and rejected report states. |
| M-07 | `Expense categories` (`/money?tab=categories`) | Pass | **Dec 2.** Created, edited and archived a synthetic category in the browser. The detail retains archive history and exposes Restore. |
| M-08 | `Reporting` (`/money?tab=reporting`) | Pass | **Dec 1.** Home and Reporting expenses matched for the explicit November range. An inverted range displayed an alert. All three property states passed in the earlier browser run. |
| MT-01 | `Issues` Filters & `More filters` | Partial | **Dec 2.** Status, property, category, priority, reporter fields, evidence, linked expense, follow-up and date controls updated their URL filters. Clearing returned to the Maintenance URL. The issue list assertion needs a revised region locator. |
| MT-02 | Report Issue & Detail Lifecycle | Partial | **Dec 2.** The empty browser form stayed open. A labeled issue was created via API and started via the browser. It was cancelled during cleanup after the scripted resolution submission stopped. The UI resolution submission remains open. |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Partial | **Dec 1.** Quote and appointment panels verified. Full cross-link and mutation lifecycle still needs coverage. SMOKE-05 scheduled and finished an appointment and checked Home parity. |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The full UI suite verified seeded concerns and empty filtering. |
| PR-01 | Filters, `More filters` & Pagination | Partial | **Dec 2.** Base and advanced provider filters and clear passed. All 20 fixtures fit on one page. No next-page control was available. |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| PR-03 | Provider Categories Link & CRUD | Pass | **Dec 2.** Created and edited a browser-only synthetic category, archived it, verified its reason in the archive history, and restored the original active count. |
| S-01 | Appearance & Home Refresh | Pass | **Dec 1.** Appearance persistence covered by G-04. Browser refresh preference persisted and was restored. |
| S-02 | Navigation Order & Visibility | Pass | **Dec 1.** Reorder saved and Providers was accessible in desktop More. Exact initial preferences restored in cleanup. |
| S-03 | AI Assistance (`/settings/ai`) | Blocked by plan | **Dec 1.** HTTP 200 with the documented Free Pilot restriction. Model and draft mutations cannot run on this plan. |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Partial | **Dec 2.** A labeled office with two suites was provisioned and opened in the browser. Add suite opened, but the scripted field interaction stopped before commit. The property was archived. Suite classification and restore remain unverified. |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Partial | **Dec 1.** The seeded two-suite property opened. The schedule/reschedule/replace/cancel sequence remains unverified. |
| P2-OW-01 | `Change ownership` & Share Validation | Partial | **Dec 1.** Ownership change opened; the invalid and valid share submissions still need a purpose-built test owner. |
| P2-OW-02 | Primary Contact Switching & Removal | Partial | **Dec 1.** Contact detail UI rendered. Primary switching and deletion still need a synthetic contact. |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Partial | **Dec 1.** Shared identity route resolved. Cross-role reuse remains unverified. |
| P2-PR-01 | Provider Sub-records Lifecycle | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Partial | **Dec 1.** Provider identification UI was accessed. Masking and assignment gate require a new synthetic provider. |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-LS-02 | Renewal Options | Partial | **Dec 1.** Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Partial | **Dec 1.** Signed-lease UI rendered. Creating and completing the full lifecycle remains unverified. |
| P2-LS-04 | `Void lease` Discovery & Execution | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. SMOKE-03 executed and verified Void lease on a draft. |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed deposit, return and replacement. |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise verified draft, approved and completed settlements. |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. The isolated seed exercise executed verification and rejection for synthetic owner rent reports. |
| P2-MT-01 | Edit Issue & Correct Reporter | Partial | **Dec 1.** Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Partial | **Dec 1.** Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Partial | **Dec 1.** Issue detail rendered. Remaining state transitions still require explicit checks on synthetic records. SMOKE-05 verified appointment scheduling and completion. |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Partial | **Dec 1.** Browser create, start and edit completed. The API verified cancel and reopen. Timed deadlines, timezone and DST remain unverified. |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Partial | **Dec 1.** The browser saved waiting context and Home displayed the test task. Reschedule, remove date and clear passed via authenticated API. |
| P2-TK-03 | Task Reminders | Partial | **Dec 1.** Two browser reminder creations succeeded. Separate acknowledgement and dismissal passed via API without moving the task status. |
| P2-TK-04 | Conversations Draft → Record → Correct | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Partial | **Dec 1.** Browser entry and rendered control verified. Remaining checklist actions still require execution. |
| P2-FL-01 | Attach, Download & Archive Evidence | Partial | **Dec 1.** Browser uploaded and verified exact downloaded bytes. API archived the association and verified the issue stayed cancelled. Browser archive submission remains unverified. |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Partial | **Dec 1.** Settings returned the expected revision 409 and preserved the second tab's changes. Record-edit conflict still needs coverage. |

### Cleanup

- No record was committed in this case.
- Exact labeled record is archived.
- Recovery returned zero unfinished forms.
- Owned synthetic issue is cancelled.
- Owned synthetic office is archived.
- No active record remains in this case.
- The only remaining draft belonged to the labelled synthetic issue resolution. Discard returned HTTP 200 and the recovery endpoint confirmed zero unfinished forms.

```text
/home 200 no-store, no-transform selfScript=true beacon=false
/settings 200 no-store, no-transform selfScript=true beacon=false
/nonexistent-route 404 no-store, no-transform selfScript=true beacon=false
/properties/not-a-uuid/overview 404 no-store, no-transform selfScript=true beacon=false
Settings 200 ready
Unfinished forms 200 0
```

## Open findings

### Fresh owner-paid expense seed across the Pacific and Eastern date boundary

**Steps to reproduce**

1. Use a new empty isolated demo workspace and run the CLI seeder at 2026-12-02T06:00:00Z, while Pacific properties are still on December 1 and some managed properties have entered December 2.
2. Inspect the seed operation `expense-owner_1-0` and the request to `POST /api/expenses`.
3. Compare the expense paid date with the seeding property's local ownership effective date.

**Expected result** The seeded owner-paid expense uses a date covered by the property's ownership, and all seed operations complete.

**Actual result** The endpoint returned HTTP 409 with `finance_conflict` and “Party payer was not a client owner on the paid date.” The property had already entered its next business day. The fixed verifier passed against an existing workspace at the same split-hour clock.

**Cleanup** The experiment used isolated temporary data. There was no Demo A mutation.

### Other unresolved observations

- The remaining manual cases are listed by row. Free Pilot disables AI preference and draft lifecycle controls. The applicable write sequences need complete browser coverage for their named fixtures and transitions.
- The previous Providers transport timeouts did not recur in this full suite. The one-off Lease directory 422 from the December 1 manual pass remains unclassified. [Previous findings](live-interaction-test-results-2026-12-01-seed-parity.md#open-findings)
- Some checklist language needs to reflect the current layout and data. The property-status info popover is absent, and the 20 seeded providers fit on a single page.
