# Owner workflow delivery checkpoint

[Prioritized plan](owner-workflow-audit-follow-up.md) · [Baseline verification](../ui/owner-workflow-test-results-2026-12-06.md) · [Operator manual](../../manual/portfolio-and-people.md#owners-and-ownership)

| Finding | Delivery |
| --- | --- |
| 1 | Date-specific ownership proposals show retained, added, removed, and changed shares. Changing the baseline after editing requires explicit review. A resumed proposal that differs from the recorded owners also requires review. |
| 2 | Make primary uses the registered contact form and original operation receipt for interruption and stale-source recovery. |
| 3 | Owner Conversations groups directly linked owner-only conversations separately from current-property activity. |
| 4 | Owner Money opens reporting using current-property membership, date range and source metric. Owner rent reports remain separately accessible. |
| 5–6 | Archive filters include former and archived-property context by default. Archive lists active relationship and role blockers and provides a route to resolve them. |
| 7–8 | Scheduled scope and the property timeline expose future transfers and confirmed reschedule/cancel. Superseded same-day rows stay in audit and are excluded from effective former intervals. |
| 9–11 | Owner actions use workspace and record eligibility, including whether the owner has any active current property. Links preserve return context and restore focus. Owner Information review shows actionable items first on each page and discloses completed states with property attribution. |
| 12 | Excluded by request. |
| 13 | Browser selectors follow the current product. Query-plan coverage includes CTE statements. The manual documents the delivered workflows. |

Focused validation used disposable workspaces. The final Owner and shared-contact Playwright run passed all 17 scenarios, and a follow-up run passed the expanded browser Back and Forward case. The focused backend run passed 243 tests. Follow-up backend runs passed 9 guard cases, 25 Operator overview and coverage cases, and the Owner Money source and local-midnight pagination regression. Ruff, frontend lint, formatting, type checking, and contract reproducibility passed.

The browser run covered explicit back-link and keyboard-focus restoration. Continuation expiry and an Owner-specific backup/restore drill were outside this focused run. No hosted deployment was made.
