# Owner Concern workflow follow-up after the December 5 audit

Implemented. The follow-up addresses the workflow gaps identified in the audit. [Implementation checkpoint](owner-concern-workflow-second-follow-up-checkpoint.md) · [Audit results](../ui/owner-concern-workflow-test-results-2026-12-05.md) · [Previous follow-up](owner-concern-workflow-follow-up.md)

## Batch 1 · Protect review decisions

| Item | Change | Acceptance criteria |
| --- | --- | --- |
| 1 · Duplicate review | Reset the confirmation and reason when the matching context changes. Bind approval to the context and the candidate set presented for review, then check it against the current set when creating the concern. | Changing owner, property, type, rental, lease, or tenant requires a fresh review if matches exist. A newly matching concern invalidates the old approval. Reload and draft resume preserve the narrative and require a current check. Retrying a committed submission returns the original concern. |
| 2 · Closed-concern follow-ups | Enforce the active-state rule in the follow-up command and use the same rule when opening the form directly. | Resolved and dismissed concerns cannot gain an official follow-up through a stale form or direct API call. A concurrent closure retains the draft and explains how to proceed. Reopen is offered only when available. Recovery of a previously committed follow-up still returns its original task. |
| 3 · Resolve and dismiss review | Verify the reviewed active task set at commit. Show concern follow-ups and other related tasks distinctly wherever they affect the decision. | A task added, completed, deleted, or materially changed after review requires another review, including changes outside the first preview page and changes that leave the count unchanged. Closing a concern leaves tasks independent. Acknowledging the refreshed list permits submission. |

## Batch 2 · Finish navigation and evidence management

| Item | Change | Acceptance criteria |
| --- | --- | --- |
| 4 · Conversation intake | Share property and owner eligibility between the conversation shortcut and the concern intake picker. | Eligible inbound conversations linked through rentals, leases, rent periods, issues, or concerns can start intake. A single eligible context is prefilled. Ambiguity prompts a named choice. Outbound, archived, unrelated, or wrong-owner sources get an explanation or no shortcut. Changing scope rechecks the selected origin and retains the narrative. |
| 5 · Linked evidence | Make ordinary conversation links manageable beyond the recent preview. Add a route to older file-removal history and provide clear feedback for association changes. | A removable conversation remains manageable beyond the first 20 links. Original and concern-created links retain their protection. Older file removals can be reached without fetching all history at once. Unlink or remove preserves the source record, shows the result, and restores useful focus after success or failure. Lost replies recover without duplicating the operation. |
| 6 · In-progress triage | Decide whether returning a concern to Open is an intended operator action. Expose **Return to open** if supported. Otherwise make the command reject the transition. | UI, command rules, and history agree. Reopening a closed concern retains its reason and replacement safeguards. The operator can distinguish a triage change from reopening after closure. |
| 7 · Paginated queues | Bind continuations to a consistent ordering or require a clear restart after a relevant source change. | A priority, membership, or status update between pages cannot silently duplicate or skip records. An invalid continuation offers a restart with the current filters. Verify the same behavior for paged conversation choices if their ordering or membership can change. |

## Batch 3 · Make decisions easier to understand

| Item | Change | Acceptance criteria |
| --- | --- | --- |
| 8 · Filters | Preserve the selected property when changing owner. Clear only dependent filters that no longer apply. Make lease and tenant choices reflect the selected owner and rental while retaining access to historical concerns. | Owner changes keep property, queue, and unrelated filters. Incompatible lease and tenant filters clear with a useful explanation. A historical period remains findable. Temporary picker errors have an explicit retry and preserve selection. Empty results explain incompatible filters without silently broadening scope. |
| 9 · Target corrections | Show the original and proposed targets side by side, including concern type and originating conversation where applicable. Explain why a correction needs a new concern and capture a correction reason separately from dismissal. | Before saving, the operator can see what will change and what evidence will carry forward. An unchanged context directs the operator to edit or reopen as appropriate. A concurrent replacement shows the existing successor. The predecessor, its original receipts, and its audit trail remain available. |
| 10 · Search and recovery | Confirm whether subject-only search serves the queue. Either name that scope or add a deliberate way to search description text. Add an explicit retry for direct concern loads and failed name lookups. | Search scope is clear. A transient load failure remains distinct from no matching concern, and retry keeps URL filters, entered text, and return context. |
| 11 · Test and manual alignment | Update stale browser contracts alongside each change and document any operator-facing workflow changes. | Checked-in tests use the current named controls and direct Home links, while retaining behavior assertions. The manual covers intake eligibility, evidence retention, and closed-concern follow-ups. |

## Focused validation matrix

| Area | Checks |
| --- | --- |
| Happy paths | General rental, vacancy, lease and tenant intake. Owner and conversation shortcuts. Edit, start, resolve, dismiss, reopen, and target correction. Follow-up with or without a date. File upload, download, removal, and conversation associations. |
| Invalid combinations | Wrong owner, property, rental or tenant. Ineligible origin. Outdated duplicate approval. Closed concern follow-up. Stale closure review. Protected conversation unlink. No-op or second target correction. |
| Retry and concurrency | Lost response and reload for concern, task, association and transition writes. Candidate or task changes immediately before commit. Duplicate idempotency keys. Concurrent reopen and replacement. |
| Rollback and persistence | Stale or invalid decisions leave no concern, task or link side effects. Successful events, original receipts and associations survive restart and encrypted backup/restore in a disposable workspace. Run schema checks if the implementation changes storage. |
| Read bounds and navigation | Changed results during pagination, independent filters, large association sets, name and property lookup failure, keyboard control, Home and contextual return. Verify bounded reads without one request per result. |
