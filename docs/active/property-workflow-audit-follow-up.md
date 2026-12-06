# Property workflow audit follow-up

The December 6 audit at revision `6446b294` found gaps in Property creation, edit, lifecycle, navigation and downstream handoffs. [Verification matrix and reproduction steps](../ui/property-workflow-test-results-2026-12-06.md).

Preserve independent occupancy and leasing status, Property-local business dates, effective-dated ownership, historical records, and the existing Lease and Money authorities. The implementation builds on the delivered vacancy and availability workflows. [Portfolio](../modules/portfolio.md) · [Operator experience](../ui/operator-experience.md) · [Manual](../../manual/portfolio-and-people.md).

[Implementation checkpoint](property-workflow-audit-checkpoint.md) records delivery and verification. Item 2 is excluded from this change at the operator's request.

## Batch 1 · Prevent avoidable data and lifecycle mistakes

| Order | Slice | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 1 | Warn before creating a likely duplicate | Check normalized address including unit and show the matching property name and state. Offer Open existing and an explicit Keep separate choice, including legitimate same-address entries. Preserve the draft on Back and recheck on submit. A retry after a lost response returns the original property. Cover active, archived, differently cased and same-building/different-unit records. | Implemented |
| 2 | Make the time-zone result of an address edit explicit | Show the current zone and explain what saving will do if the address crosses zones. Make keeping the current zone and applying the address-derived zone distinct choices. An untouched zone field must not silently send an override. A name, notes or street-only edit preserves the zone. Cover an explicit override, a move between US zones, failed address resolution and the effect on local-day schedules. Keep recorded dates and UTC event instants intact. | Skipped |
| 3 | Show archive blockers and the scope of restore | List affected rentals, blockers and eligible links to resolve them before enabling Archive. Cover active or future leases, actual occupancy, scheduled changes, and last-suite protection. Explain which rentals will return on restore and which independently archived rentals will stay archived. Keep final checks and the cascade atomic and revision-safe. | Implemented |
| 4 | Keep Property actions available only where they make sense | Offer Record concern only when the selected property is active and has an eligible current client owner. On active self-owned properties explain the requirement in context if useful. Audit Maintenance, Conversations, Tasks, Lease and review actions independently. Keep reading history and any explicitly supported historical recording. Provide a Restore route where restoration is what makes the action possible. | Implemented |

## Batch 2 · Keep context and recover in place

| Order | Slice | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 5 | Send View transactions to scoped Money reporting | Pass the Property and exact selected From and Through dates to the same Money reporting entry used for equivalent period activity. Make historical scope visible and consistent with the originating summary, retain metric drill-downs, use app-wide date and currency formatting, and restore focus and scroll on return. | Implemented |
| 6 | Show actionable source failures | Give the failed Property, rental or section read an operator-language message and Retry next to the affected area. Preserve filters, scroll and editable drafts. Keep independent successful sections usable where their source context is known. If the original submission outcome is unknown, keep its read-only lookup independently reachable. A retry never submits a write. | Implemented |
| 7 | Restore directory focus and make the Property picker scale | Give the property, owner, rental, and overflow links stable return anchors. Back restores the exact filter and page before focusing the opener. Keep the named Property dropdown and add bounded search for portfolios larger than the first option page. Give longer result sets a usable previous-page path. Represent supported filters in the UI, clear incompatible cursors, and keep selected options visible across reload and navigation. | Implemented |
| 8 | Fix the narrow Maintenance tab overflow | At 320, 390 and desktop widths, verify all canonical tabs with short and long names and multiple suites. Only the tab strip scrolls horizontally where necessary. Actions and card details wrap within the page in both themes. | Implemented |
| 9 | Align Property terminology, manual and browser tests | Use the actual Overview action entry points and canonical routes. Decide on a consistent Home/Office/Suites versus generic Units label policy, and match the manual and accessible names. Update stale tests without dropping coverage of edit prefill, immutable unrelated facts, lost responses, responsive controls and observable autosave. | Implemented |

## Batch 3 · Close verification and product decisions

| Order | Slice | Acceptance criteria | Status |
| --- | --- | --- | --- |
| 10 | Finish end-to-end branch coverage | Test whole-office creation and both suite lifecycle paths, property restore, historical ownership and record handoffs, create/edit stale changes and unknown outcomes, read-only capability, and forced failures. Where a backend test already proves the invariant, add browser coverage for the operator decision or recovery step. | Implemented |
| 11 | Explain how to handle a wrong property type or rental layout | Decide whether any pre-use type/layout correction is allowed. If the graph already has leases, occupancy or financial history, keep the edit unavailable and give the supported recovery route. Avoid introducing historical rewrites or automatic unit conversion in this batch. | Implemented |

## Validation matrix

| Area | Focused qualification |
| --- | --- |
| Normal paths | Home, condo, townhome, whole office and suites. Self-owned, managed and co-owned. Create, edit, archive, restore, scoped history and named keyboard handoffs. |
| Invalid combinations | Duplicate review, conflicting address or zone, blocked archive, last active suite, ineligible owner concern and read-only runtime. |
| Retry and persistence | Recover an interrupted create, edit, archive or restore without repeating the write. Reopen a draft with the original selections. Recover scoped reads and verify Back restores focus. |
| Transactions and history | Verify a rejected cascade leaves all statuses unchanged. Restore only the rentals cascaded by that archive. Verify ownership periods, lease history and recorded status dates still match their sources. |
| Read bounds | Verify dropdown and directory pagination across at least two pages, exact filtered totals, stable return cursors and a bounded query count with multiple rentals. |
| Backup and restore | If a slice changes stored facts or cascade semantics, restore a disposable workspace copy and compare inventory state, status and ownership history, and operation receipts. |
| Presentation | Run at 320, 390 and desktop widths and in both themes. Use keyboard-only entry and return for directory navigation. Verify that an unavailable read never reads as zero results. |
