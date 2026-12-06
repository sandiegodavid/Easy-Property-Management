# Provider workflow delivery checkpoint

[Prioritized plan](provider-workflow-audit-follow-up.md) · [Original audit](../ui/provider-workflow-test-results-2026-12-06.md) · [Operator manual](../../manual/portfolio-and-people.md#providers-and-categories)

| Item | Delivery |
| --- | --- |
| 1 | Add provider supports shared identity search, designation, and archived-role recovery. The form requires renewed acknowledgment when the reviewed name, contact details, or candidate set changes. |
| 2 | Provider profiles can save with zero official IDs, including after removing the last ID. Full numbers stay optional and hidden by default. |
| 3 | Direct and quoted assignment use the same readiness check. Provider setup preserves the Maintenance draft. The Provider ID check applies to assignment and reassignment. Quote creation and Finance expense/link commands have no Provider ID requirement. |
| 4 | Category assignment filters out existing active assignments and shows a catalog-restore handoff when needed. Source review reads both Provider and category revisions. |
| 5 | Profile edits are independent of the catalog. Provider choices, contacts, property reads and history expose retry where they fail. Resuming a Provider submission can reach the original receipt even if the source cannot load. |
| 6 | Archive previews the Provider's current Maintenance assignments by issue. Restore identifies an archived shared contact. Existing engagements and child lifecycle states are retained. |
| 7 | Provider profiles, categories and child cards have lazy, bounded History. Provider history excludes full ID numbers. |
| 8 | Filtered directory, action links and contact links preserve their return context. Archived-record visibility replaces the current URL state. |
| 9 | Read-only or archived contexts show the actions that are available and keep retained detail readable. |
| 10 | Current Maintenance work, recorded journal entries and manually entered other work are presented separately. Other work uses named property search and exact property lookups. The property-scoped directory explicitly covers manually recorded other work. |
| 11 | Directory advanced filters show active counts, stale category context remains readable, and Previous and Next retain filter scope. Maintenance Provider and work-history property pickers support named search. |
| 12 | References expose phone and email links. Provider Details links to its shared contact and related Tasks and Conversations. Reputation links retain their explicit external-open behavior. |
| 13 | Updated form copy, saved-screen handoffs, manual and focused acceptance tests. |

## Validation

The focused backend run passed 162 tests in disposable workspaces. It included original receipts, dual Provider/category revision checks, rollback, encrypted backup/restore, and exact current-assignment membership after reassignment. Ruff lint and formatting passed on changed Python files.

The focused Playwright run passed 27 cases. It includes shared identity reuse, ID masking and last-ID removal, quote and paid-expense linking without an ID, quoted assignment after adding an ID, and creating a Provider from an unfinished quote. It also exercises category outages, original receipt recovery during a Provider read outage, category and child history, return focus, work journal correction, and named paid-expense selection. No hosted data or services were used.

After adding inline retry to a resumed form with an unavailable source, three affected profile, recovery, and category scenarios passed on the rebuilt package. The full repository test suite was outside this focused validation.
