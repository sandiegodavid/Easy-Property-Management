# Vacancy workflow follow-up

Implemented. See the [implementation checkpoint](vacancy-workflow-checkpoint.md). This plan covers rental occupancy, leasing availability, and the handoff between vacancy and a lease. Occupancy and leasing availability remain independent. Unknown occupancy stays out of vacancy totals, and a contractual end date alone does not establish move-out. [Audit and test results](../ui/vacancy-workflow-test-results-2026-12-05.md) · [Portfolio rules](../modules/portfolio.md#occupancy-and-availability) · [Operator workflow](../../manual/portfolio-and-people.md#edit-classify-and-schedule-changes)

## Batch 1 · Make offered actions work

| Item | Change | Acceptance criteria |
| --- | --- | --- |
| 1 · Initial occupancy | Route **Set occupancy** on an unclassified rental to its initial classification, with occupancy ready to enter. Direct source-conflict reviews to the owning record. | A new rental can save Vacant or Occupied for its local today from the unit card. The operator can also set leasing availability. Availability-only classification preserves occupancy. Unknown, conflict, and unavailable states get different next steps. |
| 2 · Scheduled vacancy | Give future manual records one editing path for status, note, or date and one cancellation action. Keep a current-period correction separate. Explain when a later or lease-owned transition blocks changes. | Every visible action can operate on its displayed record. Changing a status keeps the scheduled date unless the operator changes it. A blocked earlier transition identifies the later transition to review. An edit or cancellation leaves present occupancy intact. |
| 3 · Leasing dates | Apply the same property-local date rules on initial classification and subsequent changes. Explain why a date is required or invalid next to the field. | Both forms reject a newly entered past date under the current change rule. **Available later** alone asks for a date. A previously recorded date still becomes effective on its local day. Saved drafts retain valid inputs when the operator fixes a date. |
| 4 · Lease-owned vacancy | Distinguish a vacant unit whose lease is still signed from vacancy after the lease has ended. Link to the move-out or ending record and explain what can be prepared now. | Early move-out shows the unresolved lease and a link to finish its ending or termination. A draft can remain useful for planning, with any signing blocker explained before submission. An ended or terminated source is named accurately and hands off to a successor when eligible. |

## Batch 2 · Make vacant rentals easy to find and review

| Item | Change | Acceptance criteria |
| --- | --- | --- |
| 5 · Exact rental navigation | Open the selected home or suite from Home’s Vacant and Unknown lists. Reuse the existing rental target and return behavior. | On a narrow screen, opening the second suite shows its heading and focuses the target. Back restores the original Home filters, page, scroll position, and focus. |
| 6 · Vacancy list context | Show leasing readiness alongside physical vacancy. Use purposeful labels for **Available now**, **Available later** with its date, **Not available**, and **Availability not set**. | The operator can tell which vacant units can be offered without opening each card. Home counts still measure occupancy across active inventory. A failed leasing-status read appears as unavailable. |
| 7 · Unit-level combined filters | Give the operator a result for rentals that satisfy both vacancy and the selected availability. Make the scope and counts explicit on Properties. | For an office with one vacant/closed suite and another occupied/available suite, a query for vacant and available now returns no matching suites. The property directory identifies matching suites and distinguishes property counts from rental counts. |
| 8 · Current and historical occupancy | Show when the current state began and who recorded it. Make prior occupancy, cancelled schedules, and corrections reachable from the rental. | An operator can find a previous vacancy and its reason or source. Correction actions reflect which periods the app permits editing. A stale correction link points to a real destination and explains how to continue. |
| 9 · Vacancy dates and freshness | Add a discoverable view of scheduled vacancies. Refresh effective status when a property crosses a recorded transition or when returning to a stale screen. | A future vacancy remains outside today’s count. The transition appears with a property-local date. When the date arrives, the current status and filtered results agree after refresh. Expired Home continuations explain how to restart while retaining scope. |

## Batch 3 · Improve the operator’s decisions and test coverage

| Item | Change | Acceptance criteria |
| --- | --- | --- |
| 10 · Same-day changes | Explain the one-transition-per-day rule where the operator chooses an occupancy date. Offer correction when the same-day entry was wrong. Treat support for two real transitions on one day as a separate model decision. | An operator with a same-day record can see the conflicting date and open that record. A genuine move-out follows the lease path where applicable. The UI never directs the operator to overwrite a correct history entry. |
| 11 · Rental readiness handoff | Give a vacant rental one contextual next action. Use existing availability, lease and inspection records to explain where to go for preparation, lease drafting, or historical review. | A vacant but unavailable rental remains visibly unavailable with an explicit leasing-status action. A ready rental links to its lease draft or lease start. Optional turnover work can link to inspections or tasks without assuming vacancy proves readiness. |
| 12 · Labels and regression tests | Align Home, Property, review and form labels. Use one contextual Back link and a readable date on occupancy Information review. Update stale Playwright selectors and add tests that actually save through the entry links. | Whole homes use home terminology and office suites use suite terminology. Availability and occupancy controls use consistent labels and accessible names. Information review returns to its actual origin and records acknowledgment without changing status. Checked-in browser tests exercise successful and rejected submissions, including recovery after the reply is lost. |

## Focused validation

| Area | Checks |
| --- | --- |
| Setup and permissions | New home, whole office and multi-suite office. Occupancy-only, availability-only and combined classification. Foreign and stale rental IDs, archived writes, occupied or scheduled archive blocks, restoration. |
| Dates and lifecycle | Today, earlier and future dates in multiple property time zones. Scheduled vacancy becoming current, replacement/reschedule/cancel, older transition blockers, correction and retained history. |
| Lease handoffs | Signed occupancy, ordinary move-out, early move-out with unresolved lease, accepted termination, corrected or retracted vacancy, continuous renewal, re-letting after closure. Confirm rent and deposit handoffs follow existing Finance rules. |
| Read models | Independent occupancy and leasing intentions, same-suite filters, inactive inventory exclusion, exact counts, stable paging or restart, unavailable versus empty, exact navigation with return focus. |
| Recovery and integrity | Stale write retains draft inputs. Checking a lost response reconciles one operation. A rejected combined write rolls back both axes. Verify persisted timeline after a restart and backup/restore where a data change warrants it. |
