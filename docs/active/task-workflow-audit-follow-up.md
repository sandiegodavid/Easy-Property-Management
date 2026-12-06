# Task workflow audit follow-up

**Status:** Implemented. See the [delivery checkpoint](task-workflow-checkpoint.md) for verification. [December 6 verification and reproducible findings](../ui/task-workflow-test-results-2026-12-06.md)

[Task module](../modules/tasks.md) · [Task workflow design](TASK_WORKFLOW_UI_DESIGN.md) · [Operator manual](../../manual/tasks-and-evidence.md)

Keep the deadline, waiting follow-up and reminders independent. Task actions preserve source lifecycles and the original operation receipt. Home remains the portfolio overview, and Tasks remains the full queue and history.

## Batch 1 · Protect state changes and make records reachable

| Slice | Scope | Acceptance |
| --- | --- | --- |
| 1 · Complete and recover (T1, T3) | Share the completion flow across cards, detail and Home. Route inline transitions through existing durable recovery, or provide equivalent original-key receipt handling. | One click opens confirmation. Back or Cancel leaves the Task unchanged. Outcome note survives completion. A committed response lost for Start, Complete, Reopen, Clear waiting, Acknowledge or Dismiss reconciles one original action without a fresh key. A genuine stale revision preserves input and offers current-state review. |
| 2 · Filter and page correctly (T2) | Send multi-status values to the existing Task API before pagination. Keep order, filter membership and cursor handling coherent. | With more than a page of earlier terminal tasks, the first active page includes the matching active records. Mixed status, priority, deadline and scope have no gaps or duplicates. An empty scanned page with a continuation does not claim there are no matches. |
| 3 · Restore related links, failed reads and eligibility (T4, T9, T14) | Use named contextual links, including Conversation, and visibly recover failed detail, reminder and summary reads. Use authoritative delete eligibility instead of inferring it from a reminder preview. | Typed links open the exact source and Back restores the Task, view and focus. Missing, archived and unavailable source states are distinct. A failed summary leaves the queue usable. A failed reminder read can retry in place. Delete explains acknowledged or pending reminder blockers and remains unavailable when eligibility is unknown. Read-only browsing exposes no active write action. |

## Batch 2 · Make schedules and triage easier to use

| Slice | Scope | Acceptance |
| --- | --- | --- |
| 4 · Make calendar information consistent (T5, T7) | Share all-day and exact-deadline formatting, and apply one reminder zone rule. | All-day dates show the same calendar date everywhere without midnight. Timed deadlines and follow-ups keep their saved zones. Reminder list, detail and confirmation agree for linked property, explicit deadline override, unlinked and ambiguous context. |
| 5 · Make all reminders reachable (T6, T8) | Build a bounded due-reminder queue with direct anchors and paginated history. Provide wrapping or stacked mobile status and reminder controls. | Every reminder is reachable across pages, including multiple reminders on one Task and histories beyond 100. Jump opens the actual reminder. Due controls wrap and remain keyboard operable at 390px in both themes. |
| 6 · Align filters, sorting and waiting actions (T10, T11, T13) | Add named scope and contextual status, priority, deadline and follow-up filters. Clarify global counts, previous/next paging and expired-cursor recovery. Use the dedicated scheduling controls from the normal Task entry points. Keep outcome history in newest-outcome order. | Scope and date filters have predictable effects. Wait replacement, reschedule, date removal and clear have different labels and consequences. Reminder presets work from Task detail. Reopen explains what will remain cleared. Waiting on an external party never hides an overdue deadline. |

## Batch 3 · Restore contract coverage (T12)

Repair browser coverage in the implementation slice that changes the relevant workflow. Update the manual, module guide and original UI design so they describe the delivered controls and explicit decisions. Retain Task and source independence through all changes.

| Validation area | Required proof |
| --- | --- |
| Happy paths | Standalone and contextual create, edit and resume, all deadline modes, Start, Complete, Cancel, Reopen and Delete, each waiting and reminder action, Home handoff and contextual return. |
| Invalid and unavailable | Missing or archived sources, invalid related-type pair, invalid local time, failed Task and reminder reads, multi-status overlap, read-only and stale pages. |
| Retry and rollback | Committed and uncommitted lost replies, changed payload with the same key, competing edits, persistence across reload, and rollback when any required state or audit write fails. |
| Persistence and restore | Terminal waiting/reminder disposition, deletion tombstones and historical receipts through encrypted restore. |
| Query budgets | Scoped status paging and reminder/history continuations remain bounded, without per-row source reads. |
| Interaction | Native controls, keyboard focus, narrow English and long titles, all-day display across zones, previous/next navigation, and clear recovery acknowledgement. |
