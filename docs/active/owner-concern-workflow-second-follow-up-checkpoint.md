# Owner Concern follow-up implementation checkpoint

Implemented on the current branch. [Follow-up plan](owner-concern-workflow-second-follow-up.md) · [Original audit](../ui/owner-concern-workflow-test-results-2026-12-05.md) · [Operator manual](../../manual/maintenance.md#owner-concerns)

| Batch | Delivered |
| --- | --- |
| Review safeguards | Duplicate approval is scoped to the selected context and the matching concerns' revisions. The create command checks it in the write transaction. Resolve and dismiss check the full active task set, including tasks beyond the preview. Closed concerns reject new official follow-ups while original committed receipts remain recoverable. |
| Intake, evidence, and triage | Recorded inbound conversations can start concerns through direct and indirect property links. The shortcut preselects one eligible context or offers named choices. The concern record provides access to older conversation links and file removals. Unlinking gives feedback and restores focus. An in-progress concern can return to Open. |
| Filters, corrections, and recovery | Changing the owner keeps the selected property and clears dependent lease and tenant filters. Lease choices exclude drafts. The queue and conversation searches detect stale continuations. Corrections compare original and proposed context, require a reason, and link to an existing replacement if another operator already created one. Subject-search scope and retry actions are explicit. |

Queue and conversation-choice continuations use the workspace audit marker. An intervening audited change can require a restart, including an unrelated write. First pages read the latest data. This preserves pagination consistency without holding a read transaction open across browser requests.

## Verification

- The final package passed 21 focused Chromium tests. Coverage includes a task inserted between review and commit, an attempted direct follow-up on a closed concern, duplicate review after a context change, unlinking the 21st conversation, and creating lease and tenant concerns against an executed lease.
- The final focused backend run passed 134 tests with 91 unrelated tests deselected. Coverage includes a changed duplicate set, both closure actions, terminal follow-up replay, changed priority during pagination, archived file links, and encrypted backup and restore.
- Packaged web build, contracts generation and check, frontend lint, formatting and type checks, Python lint and formatting, and `git diff --check` passed.
- Browser runs use packaged assets and disposable workspaces. No deployment or operator data changes were needed.
