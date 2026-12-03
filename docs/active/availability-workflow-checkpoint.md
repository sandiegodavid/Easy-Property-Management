# Availability workflow checkpoint

December 5, 2026 · Implementation of the [availability follow-up](availability-workflow-follow-up.md). The [audit](../ui/availability-workflow-test-results-2026-12-05.md) records the original behavior.

| Items | Delivered |
| --- | --- |
| 1–3 · Safe edits and eligibility | The editor starts with the saved availability, date, and note. A date-only edit preserves the note and a manual clear persists. The editor previews the effective setting. Units display **Available since** after rollover. Initial and ordinary forms offer actionable settings. Archived and source-managed rentals show why their availability is protected before a new edit. Recovery routes remain available for checking earlier submissions. |
| 4 · Confirmation and return | The saved confirmation identifies the exact rental, leasing status, opening date if applicable, and note. The rental link opens that unit. Availability reached through Information review provides a return to that review. |
| 5–7 · Inventory and opening queue | Properties shows portfolio-wide or selected-property inventory counts with the capture time. Status links preserve compatible filters. The summary and directory refresh on the same cadence. The separate **Upcoming leasing openings** view pages rentals by opening date and rental ID, retaining property and capture scope. |
| 8 · History | Units shows recorded availability history using the existing audit events. Date changes and notes are retained. Effective rollover derives from the saved date and does not create a new operator event. |
| 9–11 · Setup, leasing and labels | Lease drafting shows the chosen rental's availability, date, and note, and explains a pause or a lease start before the opening. Suite creation links to **Set availability**. Suite restoration shows the retained setting and links to its review. The date rule uses the **Available later** choice consistently. |

The editor uses the existing three operational choices. A retained opening date can stay in place when its note is edited after rollover. A new past opening date still fails validation. The opening queue orders property-local dates, while its continuation retains the exact captured instant.

## Validation

- **Backend.** 64 focused tests passed. New coverage verifies keeping the original opening date during later note edits, scoped counts, date-ordered paging across tied openings, and exclusion of already effective openings.
- **Playwright.** All 18 focused tests passed against the packaged app. They cover note retention, the exact suite return with focus, availability history, archive and restore, the opening queue, and refresh of scoped counts and results. Existing stale-draft, interrupted-write, coverage, and lease tests passed in the same run.
- **Browser probe.** Creating a suite returned HTTP 201 and its **Set availability** link opened that suite. From Information review, availability-only classification returned HTTP 200 and provided a return to the same review. Occupancy stayed unknown. The probe recorded no uncaught browser errors.
- **Static and build checks.** Ruff lint and format checks, npm lint and format checks, full frontend type checking, reproducible contracts, and wheel packaging passed. The validation used disposable local workspaces.
