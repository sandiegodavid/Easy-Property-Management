# Property workflow verification · December 6, 2026

Audited revision `6446b294` in disposable local workspaces using packaged browser assets and Chromium. The focused backend run passed **192 of 192** tests. The focused Playwright run passed **34 of 44** tests. Seven additional workflow defects or usability failures were reproduced directly in the browser. The narrow-page issue was reproduced in both the focused test run and the separate browser probe. [Prioritized follow-up](../active/property-workflow-audit-follow-up.md).

## Branch matrix

| Branch | Result | Evidence and limits |
| --- | --- | --- |
| Create a property and open it | Passed with gap | Progressive creation reached the saved Overview. Guided suite creation, co-owners and a sole-owner share passed. Same-name/same-address creation lacked a warning (1). Whole-office creation has backend coverage. Its complete browser path was not independently rerun. |
| Save, resume and reconcile creation | Passed with test gap | Resumption restored the shared owner form. Interrupted creation recovered to the original property. In-flight autosave assertion stopped on an outdated control label before the final checks. |
| Edit name, address and notes | Failed in part | The address edit round trip committed in the probe. Crossing time zones silently kept the previous zone (2). Old `/setup` expectations stopped two edit tests, including the lost-response test. |
| Rental structure and statuses | Passed with test gaps | Suite creation/archive, classification, independent occupancy and availability, schedule/reschedule/cancel, stale writes, and vacancy filtering passed. Rental edit and tab naming tests stopped on mismatched labels. Backend qualified last-suite protection and an independently archived suite staying archived through Property restore. |
| Archive and restore a property | Passed with gap | Archive and restore both returned 200 on the unblocked fixture. The backend suite verified an atomic cascade and retained history. The browser accepted an archive attempt with a known scheduled blocker (3). Full browser restore assertions for mixed suite state remain open. |
| Edit, schedule and correct ownership | Passed | Named Owner lookup, new contact persistence, unknown and explicit shares, effective dates, rescheduling/cancellation, and interrupted-write recovery passed. |
| Property directory, review and navigation | Passed with gaps | Conditional review, same-suite inventory filters and count scenarios passed. The filtered rental link opened the exact heading and lost focus on return (7). The scheduled-leasing-date assertion expected previous UI wording. |
| Property Overview and Units | Passed with gaps | Overview scroll, visible status and tab separation passed where assertions reached current UI. The Units read-failure probe had no in-place retry (6). The removed Property setup tab is still mentioned by tests and the manual. |
| Property Leases | Passed | Grouped drafts, bounded pages and contextual creation passed. This review followed the Property handoff rather than retesting Lease signing and settlement. |
| Property Money | Passed with gap | Period changes preserved Property scroll and explicit-period amounts used composed reads. View transactions sent the period as rent due-date filters (5). |
| Property Maintenance and Conversations | Passed with layout defect | Contextual tabs opened and the conversation display used readable local time. Maintenance caused document overflow at 390 px (8). Archived Property still offered Record conversation; its historical eligibility was not established by a mutation in this audit. |
| Property Owner concerns | Failed readiness | The active self-owned and archived fixtures offered an action whose form could not complete without choosing another eligible context (4). |
| Read-only or hosted execution | Partial | Focused backend command readiness passed. A complete per-tab read-only browser matrix and hosted/mobile-device qualification remain open. No hosted systems were exercised. |

## Reproduced findings

URLs use placeholders for disposable record IDs and omit recovery keys. Network statuses are from the probe or focused test where logged. Direct probes captured no uncaught page errors. Browser console-message collection was not enabled, so console warnings are unverified.

### 1. Duplicate Property creation has no warning

1. Create a fixture with a name and complete Portland address.
2. Open `/properties?workflow=portfolio.property.create`, enter the same name and address and save.

Expected — Review the existing match before creating a second property, with an option to continue deliberately.

Actual — `POST /api/properties` returned 201, recovery reconciled with 200 and the directory returned two matching records. The form showed no warning.

### 2. Changing the address can keep the wrong time zone silently

1. Open `/properties?workflow=portfolio.property.patch&target=<property>` for a Portland, Oregon property.
2. Change the address to Princeton, New Jersey, and save without opening the optional time-zone disclosure.

Expected — The form exposes the zone that will apply to the new address and asks for a choice if the current zone differs.

Actual — `PATCH /api/properties/<property>` returned 200 with Princeton and the original `America/Los_Angeles` zone. The browser sent the original zone as an explicit override. This affects dates for scheduled work and occupancy. The server's derive-from-address path is available when the old zone is not supplied as an override. [Form prefill](../../application/apps/web/src/workflows/portfolio.tsx#L617) · [Portfolio write](../../application/apps/server/app/modules/portfolio/application/service.py#L799).

### 3. Archive blockers appear only after a failed submission

1. Schedule a future occupancy change on the only rental.
2. Open `/properties?workflow=portfolio.property.archive&target=<property>`.
3. Check the confirmation and submit.

Expected — Name the blocked rental and link to its occupancy controls before enabling Archive.

Actual — The page displayed generic advice, enabled Archive and sent `POST /api/properties/<property>/archive`. It returned 400 with “Cancel a scheduled occupancy change before archiving this space.” An unblocked fixture archived and restored with 200 responses. Occupied rentals and last-suite protection are additional guard variants covered in backend tests. [Archive form](../../application/apps/web/src/workflows/portfolio.tsx#L936) · [Archive command](../../application/apps/server/app/modules/portfolio/application/service.py#L1059).

### 4. Owner Concern actions open an ineligible form

1. Open `/properties/<property>/overview` for an active property whose only recorded owner is You.
2. Select Record concern and read the required owner field and Save guidance.
3. Repeat for an archived property.

Expected — Offer the scoped action when an eligible client owner and active property are available. Keep historical concerns available from the archived property.

Actual — Both Overview pages offered Record concern. `/maintenance?workflow=owner_concern.create&propertyId=<property>` explained that there was no current client owner on the active self-owned fixture, and required an active property on the archived fixture. No concern write was attempted. [Overview action](../../application/apps/web/src/shared/context-reads.tsx#L1918).

### 5. View transactions opens a different period view

1. Open `/properties/<property>/money?fromOn=2026-10-01&throughOn=2026-10-31`.
2. Select View transactions.

Expected — Money opens the same property's recorded activity for the selected period, with the dates and scope visible.

Actual — Money opened `/money?propertyId=<property>&dueFrom=2026-10-01&dueTo=2026-10-31`. The initial view was Rent periods with due-date filters. The Property Money metric links already use the reporting route and an explicit report period. No failing HTTP response was observed. [Property Money handoff](../../application/apps/web/src/shared/context-reads.tsx#L1537).

### 6. Rental source failure has no in-place retry

1. Return HTTP 503 from `GET /api/properties/<property>` in a disposable browser route.
2. Open `/properties/<property>/units`.

Expected — Explain that the Property information could not load and offer Retry on the same page.

Actual — The alert displayed the injected response text and no Retry button. No write was attempted. Verify the shared header and command-source paths separately during remediation before extending the same change to those surfaces.

### 7. Directory return loses the rental link's keyboard focus

1. Open `/properties?propertyId=<property>` and activate Whole home from the card with Enter.
2. Confirm the Whole home heading takes focus.
3. Activate Back to Properties.

Expected — Restore the filtered directory, the prior scroll position and focus on the Whole home opener.

Actual — The Property filter returned and a generic section took focus instead of the opener. The probe did not measure a nonzero scroll position. No failing HTTP response was observed. [Directory rental links](../../application/apps/web/src/shared/context-reads.tsx#L930).

### 8. The Maintenance tab scrolls the whole document at 390 px

1. Set the browser viewport to 390 px.
2. Open `/properties/<property>/maintenance` using a disposable Property fixture.
3. Read the document scroll width after the tab renders.

Expected — Document width stays within 390 px. An overflowing tab strip scrolls within its own row.

Actual — Document scroll width was 391 px. The other five canonical tabs in the same probe measured 390 px. The existing shared-header test separately failed its no-horizontal-overflow assertion on an office-suites fixture. No failing HTTP response was observed.

## Focused Playwright failures

| Spec and test line | Disposition |
| --- | --- |
| `context-reads.spec.ts:753` | Old status wording. The card displayed “Available later · May 1, 2099.” |
| `context-reads.spec.ts:851` | Expected the removed Property setup tab. |
| `portfolio-status.spec.ts:493` | Narrow document overflow. See finding 8. |
| `portfolio-status.spec.ts:528` | Looked for actions inside the former Property setup panel. Verify their layout on the current Overview. |
| `portfolio-status.spec.ts:585` | Back link returned to Overview. The assertion stopped before verifying the rest of the edit flow. |
| `portfolio-status.spec.ts:688` | Reconciliation returned to Overview. The obsolete expected route stopped subsequent assertions, including the write count. |
| `portfolio-status.spec.ts:719` | Expected “Display name.” The trace showed a prefilled “Suite name” textbox. |
| `portfolio-status.spec.ts:959` | Expected a button named “Saving unfinished form…”. The test did not reach its final focus, layout and saved-state assertions. |
| `portfolio-status.spec.ts:1059` | Expected the “Home” tab label. The application now uses “Occupancy & availability.” Reconcile the test and the documented label policy. |
| `workflows.spec.ts:66` | Creation reached its new Overview. A subsequent click waited for the removed Property setup tab. |

The dashboard, related record detail and archive edge cases above were scoped to paths with a Property entry point. Remaining source-review items include a searchable picker at portfolio scale, usable previous-page navigation, a documented correction path for mislabeled property types or layouts, and a complete read-only matrix. These remain proposals or coverage gaps without separate defect reproductions.

## Commands and cleanup

- Backend from `application/` — `.venv/bin/python -m pytest -q apps/server/app/modules/portfolio/tests apps/server/app/modules/operator/tests/test_overviews.py apps/server/app/modules/operator/tests/test_directories.py apps/server/app/modules/operator/tests/test_inventory_recovery.py`.
- Browser from `application/` — `npm run test:web -- apps/web/tests/portfolio-status.spec.ts apps/web/tests/context-reads.spec.ts apps/web/tests/ownership-shares.spec.ts apps/web/tests/workflows.spec.ts --grep 'property|Property|rental unit|suite|occupancy|availability|ownership' --timeout=12000`.
- The direct Chromium probes used a separate disposable loopback server and fixtures. The browser contexts closed and the server exited normally. Playwright stopped its own test servers. No production, demo or personal workspace data was changed.
