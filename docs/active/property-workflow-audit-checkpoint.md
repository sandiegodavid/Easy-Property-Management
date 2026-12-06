# Property workflow implementation checkpoint

[Follow-up plan](property-workflow-audit-follow-up.md) · [Original audit](../ui/property-workflow-test-results-2026-12-06.md) · [Operator instructions](../../manual/portfolio-and-people.md)

Item 2, address-edit time-zone handling, was excluded at the user's request.

| Slice | Delivered behavior |
| --- | --- |
| 1 · Duplicate creation | Compare normalized address components, including the unit, against active and archived properties when the form submits. Opening a match saves the unfinished form. Creating a separate property requires a review token for the current candidates. Replays return the original receipt. A bounded match preview is returned. |
| 3 · Archive readiness | Show affected rentals, current occupancy, scheduled occupancy, signed leases and unresolved owner concern blockers as applicable. Link to the rental, lease or concern queue. The last active suite leads to the property archive flow. Restore previews distinguish rentals archived with the property from independently archived rentals. Transactional lifecycle checks still control the write. |
| 4 · Action eligibility | Property Overview requires an active property and current client owner for new concerns. Read-only workspaces can still inspect history. Maintenance actions use both workspace capability and active property status. Conversation recording for archived properties is supported by the communication link contract. |
| 5 · Property Money | View transactions opens scoped reporting with the same from and through dates. Dates and amounts use the shared formatters. Back returns to the opener. |
| 6 · In-place retry | Property and rental reads, contextual activity and maintenance reads show operator-language retry actions. An existing unresolved command is still available for a read-only receipt check when its source read fails. |
| 7 · Directory navigation | Property, owner and rental entry points restore opener focus on return. The Property dropdown searches the bounded directory, retains a selected record, and supports loading more options. Directory pagination supports Previous and Next and preserves the return page. |
| 8 · Narrow view | The Maintenance status filters wrap and the workspace content can shrink within its container. |
| 9 · Terminology and tests | Property information and history are in Overview. The tab is Occupancy & availability, with individually named Home, Office and Suite content. Updated the manual and the stale browser assertions for routes, rental forms and autosave. |
| 10 · Branch coverage | Added browser coverage for duplicate review and return, Property archive and mixed-suite restore, signed lease blockers, active/read-only/archived concern actions, Property Money, a temporary rental read failure, a successful receipt check while the Property read was unavailable, whole-office creation, and directory navigation. Added backend coverage for archived matches, separate suites, changed candidate revisions and idempotent replay. |
| 11 · Incorrect layout | Explain the correction path in Edit property and the manual. The layout stays fixed for each record. Archive an eligible setup mistake and create the correct layout separately. |

## Qualification

- The focused Portfolio and Operator backend suites passed 193 tests across inventory, context, directories and recovery. Seven additional archive and context boundary tests passed across Owner concerns, reporting, coverage and search.
- The packaged frontend build and contract reproducibility check passed. Ruff lint and format, frontend lint and format, and full frontend type checking passed.
- All 64 focused Playwright tests passed in Chromium using disposable workspaces. The suite verifies canonical tabs at 320, 390 and desktop viewport widths and exercises the archive, restore, recovery and scoped Money paths. Hosted rollout and physical-device qualification are outside this change.
