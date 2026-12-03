# Availability workflow follow-up

Implemented. See the [implementation checkpoint](availability-workflow-checkpoint.md). This plan covers leasing availability for homes, offices, and suites. Availability records when the operator intends to offer a rental. Occupancy, signed leases, maintenance, and listing activity retain their own records. A future opening date becomes effective on that date in the property's time zone. [Audit and validation](../ui/availability-workflow-test-results-2026-12-05.md) · [Portfolio contracts](../modules/portfolio.md#occupancy-and-availability)

## Batch 1 · Make changes safe and understandable

| Item | Improvement | Acceptance criteria |
| --- | --- | --- |
| 1 · Preserve the current settings in the editor | Start an edit with the saved setting, applicable date, and note. Make any note removal deliberate. | Moving a future opening date preserves the note by default. Changing status clears a date only where the new choice does not use it. A deliberate clear works. Stale revisions and interrupted saves preserve inputs and reconcile one change. |
| 2 · Make opening, rescheduling, and pausing explicit | Give scheduled availability a clear **Change opening date** path and let the same editor open now or pause leasing. Show the current setting and the intended result. | The operator can move a future date, open early, or pause before opening from one location. An opening for today previews **Available now**. After the date arrives the rental says **Available since [date]**, with the original schedule in history. |
| 3 · Clarify **Not set** and uneditable records | Use **Not set** for unclassified availability. If reverting to that state is needed, make it an explicit correction after classifying. Explain why archived or source-owned records are read-only and link to the responsible record when one exists. | A new unit cannot submit a no-op **Unknown** choice. Operational pause uses **Not available**. Archived and source-owned deep links explain the reason before opening an editor, and existing recovery receipts remain accessible. |
| 4 · Name the rental in the confirmation and return to it | Show the changed rental's name, effective availability, relevant date and note, and an action that opens that rental. | A suite's confirmation opens that exact suite with the heading in view. A return to Information review preserves its original context and shows which gap was resolved. |

## Batch 2 · Make availability easy to find and verify

| Item | Improvement | Acceptance criteria |
| --- | --- | --- |
| 5 · Align inventory counts and filters | Make portfolio-wide and scoped counts distinguishable. Keep compatible filters on drill-down and expose **Not available** and **Not set** as readily as the opening states. | A scoped count is comparable with the results it opens. Any global totals are clearly identified. Selecting **Available now** while filtering on **Vacant** keeps that filter unless the user explicitly clears it. Counts indicate rentals or properties. |
| 6 · Refresh counts and results at the same capture | Give the status summary and directory the same freshness behavior when an opening date arrives. | An open page moves a rental from Available later to Available now after its property-local opening. Refresh or restart preserves compatible scope and offers recovery for expired continuation pages. Unavailable reads never appear as zero. |
| 7 · Offer a rental-level opening queue | Provide a portfolio-wide list of future leasing openings under Properties or Home, ordered by opening date. Keep the upcoming physical vacancy list separate. | Suites remain individually identifiable, with opening date, property, occupancy, and next action visible. Filters, stable paging, and exact rental links work. A rental can enter either list, both lists, or neither according to its own records. |
| 8 · Expose availability history | Add history alongside leasing status using the existing audit events. Show what changed, when, the source, and the note when recorded. | A changed or cancelled opening retains its prior date and note. The current record remains discoverable from the history. Deliberate changes and automatic effective rollover remain distinguishable. |

## Batch 3 · Improve setup and leasing handoffs

| Item | Improvement | Acceptance criteria |
| --- | --- | --- |
| 9 · Show leasing intent in draft setup | Show the rental's availability and any opening date when selected. Explain a mismatch with the proposed lease start or an existing pause. Keep drafting available for planning. | An operator can see **Not available**, **Not set**, or a scheduled date before entering the rest of a lease. The detail links to the exact rental's availability. The app does not infer a listing or silently change the setting. |
| 10 · Offer a direct next step after rental setup or restore | Offer a targeted **Set availability** after creating an individual rental. After restoration, show the retained setting and make it easy to review. | Creation remains progressive. Restoration makes it clear when a saved opening date or leasing pause has resumed. The operator can confirm or change the restored status immediately. |
| 11 · Standardize availability terms and date errors | Use the same operator labels across Properties, Home, Information review, commands, confirmations, and validation. Keep dates and time zone explanations next to the controls that need them. | The missing-date and invalid-date messages name the actual selector option. A narrow-screen and keyboard pass covers validation, focus after save, and returning to the exact suite. |

## Focused verification

| Area | Cases |
| --- | --- |
| Initial setup | Home, whole office and suites. Independent availability-only classification, combined classification, Available now/later, Not available, choices hidden or explicit where read-only or not set. |
| Dates and transitions | Today, future and past in different property zones. Move a date, pause, open early, cross local midnight, and view the old date and note. |
| Record lifecycle | Active, archived, restored, and source-owned rentals. Availability-only modifications leave occupancy and lease records intact. |
| Discovery | Matching suites, no results, unavailable reads, identical capture or clear scope, stable continuation, and contextual return to the selected rental. |
| Persistence | Invalid combined write rolls back, stale source retains edits, interrupted reply reconciles once, audit history survives restart and backup/restore when relevant. |
| Leasing handoff | Vacant, occupied, and unknown occupancy, with intent now/later/paused. Draft planning remains available and a future opening does not change lease or occupancy facts. |
