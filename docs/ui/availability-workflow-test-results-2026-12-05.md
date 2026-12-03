# Availability workflow audit · December 5, 2026

Reviewed checkout `1b26a8c5` using the packaged app and disposable SQLite workspaces. The audit covers opening a rental for leasing, setting a future opening, pausing, recovering a save, discovering rentals, and handing off to Leasing. Availability expresses an operational intention. The audit used no hosted workspace or live listing service. [Prioritized improvement plan](../active/availability-workflow-follow-up.md) · [Implementation checkpoint](../active/availability-workflow-checkpoint.md)

## Validation matrix

| Branch | Result | Evidence |
| --- | --- | --- |
| New rental, availability only | Pass with a choice gap | The guided action saves availability independently of occupancy. The ordinary selector can also save Unknown without changing an unclassified rental's current facts. |
| Combined initial occupancy and availability | Pass | A valid combined write succeeds atomically. Invalid dates and source conflicts cannot commit half of the change. |
| Available now, Available later, Not available | Pass with an editor gap | All three settings are accepted for manual records. The date appears only for Available later. Reopening the editor loses its saved defaults. |
| Today, future and past | Pass with a display gap | Past dates are rejected consistently and local-day rollover is covered in backend tests. A date equal to today is immediately effective, while Units can still describe the saved setting as Available later. |
| Reschedule or pause a planned opening | Gap | Changing the status/date is supported by the existing edit. A date-only reschedule from the blank form cleared the note. |
| Revision conflicts, unfinished drafts and lost replies | Pass | Invalid availability can be retained as a draft. The stale-write Playwright test preserves edits and reconciles an interrupted submission once. |
| Archived and restored rental | Guard passes, UX gap | Archive excludes the suite from filtered results, a direct write is rejected, and restore preserves the scheduled date. The deep-linked form remains editable until submission and reports a generic recovery error. |
| Lease-owned or listing-owned availability | Guard passes, UX gap | The synthetic backend source-ownership cases reject unauthorized changes. Browser fixtures verify the edit action is hidden. No live listing integration was exercised. |
| Properties summary, filters and exact match | Gap | Same-suite matching is correct. The summary shows global counts alongside a scoped directory and does not refresh with filtered results. |
| Home inventory and opening-date discovery | Gap | The vacant and unknown views preserve scoped occupancy counts and show leasing status per row. There is no dedicated rental-level opening queue. **Upcoming vacancies** follows physical vacancy. |
| Confirmation, audit and return | Gap | Saving succeeds and the audit retains events. Confirmation shows internal record fields and returns to generic Units. The card has no availability history entry point. |
| Read failures and Information review | Pass | Unavailable results stay distinct from empty. An acknowledgment preserves missing facts and the current review links reach the status source. |
| Lease handoff | Gap | Drafting is allowed for planning. The form omits the recorded pause or future opening. |

**Checks.** 61 focused backend tests passed, with 161 deselected. All 11 focused Playwright tests passed, including the same-suite filter, status forms in both themes, stale and interrupted saves, archive, coverage navigation, Home read failures, and continuous renewal. Additional Chromium probes verified the gaps below at a 390 × 844 viewport. Those probes reported no uncaught page errors. The browser refresh experiment changed the availability in a second request and advanced the browser clock. The server's property-local rollover was verified separately in the backend suite. The validation scope was focused local tests. Both disposable browser servers shut down after the probes.

## Confirmed findings

### 1. Rescheduling a future opening can clear its note

1. On an active suite, save **Available later** with a future date and the note “Painting to finish first.”
2. Open `/properties/{property}/units`, select **Change availability**, and change the opening date.
3. Leave the note alone and save.

**Expected.** The editor starts with the saved status, date, and note. Changing the date preserves the note.

**Actual.** The selector started blank, with no date input visible and an empty note. `PUT /api/spaces/{rental}/availability` returned HTTP 200 and stored the new date with a null note. [Empty source defaults](../../application/apps/web/src/workflows/portfolio.tsx#L576) · [Availability write](../../application/apps/server/app/modules/portfolio/application/service.py#L1920)

### 2. An effective opening still appears as an undated future plan

1. Save **Available later** with the property-local date for today.
2. Compare the persisted setting with the availability shown on Units.

**Expected.** Show effective availability and the date it became available. Preserve the original schedule as history.

**Actual.** The write returned HTTP 200. The status read projected **Available now**, while the card also displayed **Saved availability: Available later** without the opening date. The date remained stored. [Status projection](../../application/apps/server/app/modules/portfolio/application/status_read_model.py#L57) · [Rental display](../../application/apps/web/src/workflows/portfolio.tsx#L424)

### 3. Availability counts and drill-down use different scopes

1. Create a property with a vacant, available suite and an occupied suite with a future opening. Add an available rental on another property.
2. Open `/properties?propertyId={property}&occupancy=vacant`.
3. Click **Available now** in the status summary.

**Expected.** Label the displayed counts by scope and preserve a compatible occupancy filter.

**Actual.** The summary displayed three available rentals across the disposable portfolio. The scoped result showed one matching property and its one matching suite. The summary link removed `occupancy=vacant`. The summary and directory reads returned HTTP 200. The underlying directory correctly matches both filters when explicitly applied together. [Summary request and filter links](../../application/apps/web/src/workflows/portfolio-status.tsx#L34) · [Same-suite predicates](../../application/apps/server/app/modules/portfolio/infrastructure/directory_reader.py#L75)

### 4. An archived rental's direct edit link fails late

1. Schedule a future opening for a vacant suite and archive it.
2. Open `/properties?workflow=portfolio.availability.change&target={rental}`, choose **Available now**, and save.
3. Compare the browser result with a direct availability write and an availability-filtered directory read. Restore the suite and check its saved opening date.

**Expected.** Explain that the rental is archived before offering editable controls, and link back to its record.

**Actual.** Archive returned HTTP 200. The form rendered, and submission's recovery request returned HTTP 409 with “The source is unavailable, changed, or has an official draft.” The direct `PUT /api/spaces/{rental}/availability` also returned HTTP 409, with the clearer reason “Manual status changes require an active space.” The filtered directory read returned HTTP 200 and zero matches. Restoring through `POST /api/spaces/{rental}/restore` returned HTTP 200 and retained the scheduled date. In separate browser response fixtures, Lease-owned and Listing-owned status each hid the edit action without explaining who owned the value. The backend suite exercised the source-owned write guard. [Workflow host](../../application/apps/web/src/workflows/portfolio.tsx#L637) · [Availability guard](../../application/apps/server/app/modules/portfolio/application/service.py#L1907)

### 5. Unknown is offered as an ordinary availability setting

1. On an unclassified rental, click **Set availability** from Units.
2. Select **Unknown** and save. Compare with sending Unknown through initial classification.

**Expected.** Guide the operator to a meaningful availability choice. If reverting to unclassified is supported, explain that separately from a leasing pause.

**Actual.** The editor offered **Unknown** and the ordinary endpoint returned HTTP 200, advanced the revision, and left availability Unknown. The initial classification endpoint returned HTTP 422 for the same target state. The routes have different semantics, but the first-time shortcut does not explain the difference. [Selector contract](../../application/apps/server/app/modules/portfolio/api/router.py#L132) · [Classification rules](../../application/apps/server/app/modules/portfolio/application/service.py#L197)

### 6. Leasing hides the rental's recorded availability

1. Set a vacant rental to **Not available** with a note about pending repairs.
2. Open the property's **Leases** tab and choose **Start lease draft**.

**Expected.** Keep planning available while showing the pause and linking to the rental's leasing status.

**Actual.** The draft opened with the correct rental selected. The form did not show the pause or its note. The status API still returned `not_available`. The probe ended at draft entry. [Lease entry action](../../application/apps/web/src/shared/context-reads.tsx#L1147) · [Rental picker](../../application/apps/web/src/workflows/lease-fields.tsx#L210)

### 7. The directory and summary can disagree until the page is revisited or refreshed

1. Open Properties scoped to a rental with **Available later**.
2. In a separate request, change the rental to **Available now** and keep the Properties page open.
3. Advance the browser clock 62 seconds to trigger the filtered directory refresh.

**Expected.** The summary and results refresh at a consistent capture or indicate the age of each view.

**Actual.** The filtered list went from one match to zero after its second successful read. The summary still displayed **Available later: 1**, with only its original read. The same difference in refresh behavior applies at local-day rollover. [Directory refresh](../../application/apps/web/src/shared/context-reads.tsx#L612) · [Summary query](../../application/apps/web/src/workflows/portfolio-status.tsx#L35)

### 8. The saved screen and history do not make the changed availability easy to verify

1. Set availability for the second suite on a property and save.
2. Inspect the confirmation and its Back link. Reopen the suite and look for availability history.

**Expected.** Show the suite, effective status, date, note, and a link back to that suite. Changes should be reviewable from the rental.

**Actual.** The write succeeded with HTTP 200. The confirmation displayed repeated availability states alongside internal source, record state, and attention fields. **Back to property** pointed to `/properties/{property}/units` without the suite target. The rental exposed occupancy history only. `GET /api/audit/events/space_availability/{rental}` returned HTTP 200 and two events. [Result navigation](../../application/apps/web/src/workflows/saved-command.tsx#L112) · [Audit entity](../../application/apps/server/app/modules/portfolio/application/service.py#L1930)

## Further improvements identified

- Add a date-ordered rental-level view of future leasing openings. The current availability filter groups by property and shows bounded suite previews. Home's future view tracks physical vacancy, a separate event. [Properties reader](../../application/apps/server/app/modules/portfolio/infrastructure/directory_reader.py#L145) · [Home Inventory](../../application/apps/web/src/shared/home-sections.tsx#L592)
- Give newly created or restored rentals a direct link to review their leasing setting. Creation should remain progressive, and restoration should let the operator review any retained scheduled opening before offering the rental.
- Use consistent labels between the **Available later** control and the API's **Open for leasing later** validation wording. Scope the change to availability labels and keep manual leasing intent separate from occupancy or publication. [Control labels](../../application/apps/web/src/shared/leasing-status.ts#L1) · [Date validation](../../application/apps/server/app/modules/portfolio/api/router.py#L139)
