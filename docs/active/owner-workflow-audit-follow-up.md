# Owner workflow audit follow-up

**Status:** Implemented items 1–11 and 13. Item 12 was excluded at the operator’s request. [Delivery checkpoint](owner-workflow-checkpoint.md) · [December 6 findings and verification](../ui/owner-workflow-test-results-2026-12-06.md) · [Operator manual](../../manual/portfolio-and-people.md#owners-and-ownership)

Ownership remains effective-dated per property. Party remains the shared identity and contact authority. Keep historical records, protected writes and the distinction between whole-property activity and money attributable to an owner. Owner concerns and owner rent reports keep their existing source workflows.

## Batch 1 · Prevent incorrect changes and broken handoffs

| Priority | Improvement | Acceptance |
| --- | --- | --- |
| 1 | Use the ownership set effective on the chosen change date. | Show the baseline and a before/after comparison, including additions, removals, retained owners, and share changes. If the date changes after editing, preserve input and ask the operator to reconcile against the new baseline. A future transfer from A to B cannot silently prefill A for a later change. Commit still checks revision and date rules. |
| 2 | Make **Make primary** recoverable. | Reuse the registered contact update and original operation receipt. Verify lost-before-commit and lost-after-commit, stale revision, and a competing primary selection. Keep exactly one primary per contact type, leaving independent role preferences intact. |
| 3 | Show conversations recorded directly for the owner. | Keep current-property activity and add a clearly named owner-only group, including direct conversations saved from this tab. Exclude records linked only to former properties from current-property activity. Keep deliberate navigation to former property history and preserve return focus. |
| 4 | Match Owner Money totals to their detail. | Use the same current-property scope, period and source filters in recorded transaction drill-downs, with links back to the Owner and source record. Keep **View owner rent reports** as a separate action. Label the summary as whole-property activity and preserve independent deposit balances. |

## Batch 2 · Make ownership and archival understandable

| Priority | Improvement | Acceptance |
| --- | --- | --- |
| 5 | Make archived and restored owners easy to find. | When switching to Archived, include Former and archived-property contexts by default, with an explicit scope the operator can change. A former-only restored owner stays reachable from the confirmation and the appropriate directory scope. Empty states distinguish no owners from no matching relationships. |
| 6 | Explain archive eligibility and next steps before submission. | Show each blocking current or scheduled property or other active role, and link to the correct action. Explain that Archive affects the shared identity. For a property already archived, guide the supported restore, ownership correction and re-archive sequence while keeping the guard. Separately decide whether ending ownership on an archived property should be supported. |
| 7 | Give future transfers a clear home and an explicit correction flow. | Add a discoverable Scheduled scope and a dated timeline with all scheduled intervals, names and shares. Align Current, Former, All and Scheduled labels across the directory and Properties tab. Design an explicit reschedule or cancel command with confirmation, audit and conflict handling. Ordinary edits must preserve already recorded history. |
| 8 | Describe same-day corrections as corrections. | Preserve the zero-day version in audit/history and label it as superseded. It does not qualify as a former effective period on its own. Real historical intervals remain separately browsable with clear date boundaries. |
| 9 | Show actions only when available. | Read-only views hide Add task and Record concern but retain their read links. Archived or former-only contexts explain or omit actions that require current property context. Capability failure leaves the record readable and the API remains authoritative. |

## Batch 3 · Improve discovery, navigation and qualification

| Priority | Improvement | Acceptance |
| --- | --- | --- |
| 10 | Restore return position from Owner and property links. | Owner name, capped preview, property cards, former-property Maintenance cards and contact actions retain filters, cursor, scroll and keyboard focus on return. Verify browser Back and Forward, narrow screens, and continuation expiry. |
| 11 | Give Owner Overview access to completed reviews. | The directory shows actionable reviews; Owner Overview can show all states, with actionable items first or an explicit **Show completed reviews** control. Give reviews visible property attribution and ensure an empty first page cannot hide actionable entries on later pages. |
| 12 | Add an Owner-first route into property assignment. | Provide **Add owner to a property** from the Owners header and empty state. Let the operator choose an existing property or create one, and select or create the shared identity with contact details. Search and browse should make eligible existing contacts discoverable, with enough context to tell same-name identities apart. Keep ownership as the criterion for Owner directory membership. |
| 13 | Repair and extend the acceptance contracts and manual. | Replace retired selectors, verify the full Owner activity and identity paths, and cover these reproduced gaps. Capture CTE-backed reads in the shared SQLite query-plan test and retain the covering-index and query-budget assertions. Update the manual for contact primary changes, transfer and archive behavior, and where to find completed reviews. |

## Focused validation matrix

| Area | Required proof |
| --- | --- |
| Ownership | Existing and inline individual/organization, self-owned and mixed property, known/unknown shares, unchanged save, same-day correction, multiple future transfers, invalid dates and archived property, local calendar boundaries. |
| Lifecycle | Current and scheduled blockers, active Tenant/Provider roles, former-only archive and restore, archived-property-only association, shared contacts and retained history. |
| Durability | Interrupted contact primary/ownership/archive writes, original-key reconciliation, changed payload conflict, competing editors, partial transaction failure, and encrypted backup/restore. |
| Context | Current and former property scope, direct owner communication, populated Leases and Maintenance, exact Money period and transaction contributions, owner Task and concern handoffs, and review completion. |
| UI and reads | Keyboard focus and scroll at 390 px and desktop, filtered directory page and preview count, empty/unavailable/stale states, source retry, read-only controls, indexed query budget and bounded history paging. |
