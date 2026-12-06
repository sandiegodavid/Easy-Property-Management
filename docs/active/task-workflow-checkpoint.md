# Task workflow delivery checkpoint

[Audit follow-up](task-workflow-audit-follow-up.md) · [Original verification](../ui/task-workflow-test-results-2026-12-06.md) · [Operator manual](../../manual/tasks-and-evidence.md)

## Delivered

| Slice | Work delivered |
| --- | --- |
| 1 · Complete and recover (T1, T3) | Directory, detail, and Home open the registered completion form. Task transitions and reminder actions use existing saved-form recovery. Stale actions offer Review current task and keep the operator’s input. |
| 2 · Filter and page (T2) | Send selected statuses to the directory API before paging. Keep page membership stable and distinguish a scanned continuation from an empty collection. |
| 3 · Links and read recovery (T4, T9, T14) | Resolve Conversation subjects to the exact record with a return link. Distinguish archived, missing and temporarily unavailable related records. Retry failed reads in place. Show delete eligibility from the entire reminder collection and hide write actions in read-only browsing. |
| 4 · Schedule presentation (T5, T7) | Reminder views resolve the zone from a single linked property and use the browser zone when context is unlinked or ambiguous. Due dates, timed deadlines and follow-ups retain their distinct calendar and zone rules. |
| 5 · Reminder navigation and narrow layouts (T6, T8) | Bound due and per-task reminder pages, open and focus the exact reminder, and keep the due queue’s page when returning. Wrap status and reminder controls at narrow widths. |
| 6 · Task triage and scheduling (T10, T11, T13) | Add named related-record filtering and explicit paging, order terminal-only history by outcome, and separate waiting, next follow-up and original deadline. Use dedicated scheduling editors and distinct date removal and waiting clear actions. Hide reminder history by default on active Tasks. |
| 7 · Contracts and documentation (T12) | Align focused browser coverage with the registered actions, add regression coverage for receipt recovery and reminder paging, and update the manual and module guide. |

## Validation

- Task backend module: 126 passed, including transaction/recovery and restore coverage, mixed-status history paging, reminder boundaries, and whole-collection deletion eligibility.
- Focused Chromium: 47 passed. The Work, Home workflow, and property-zone tests accounted for 42. Five supplemental checks covered Home fallback navigation, all-day creation confirmation, recovered reminder time-zone presentation, and winter/summer context displays.
- Static checks: frontend lint, formatting and type checking, Ruff lint and format for the seven changed Python files, generated API contract reproduction, and Git whitespace checks passed.
- Verification used disposable local workspaces. Both Playwright test servers stopped after the runs.
