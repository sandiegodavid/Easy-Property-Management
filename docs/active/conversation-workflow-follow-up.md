# Conversation workflow follow-up

**Status:** Implemented and checked with focused backend and browser tests. See the [delivery checkpoint](conversation-workflow-checkpoint.md).

[December 6 verification and reproduction steps](../ui/conversation-workflow-test-results-2026-12-06.md) · [Communications module](../modules/communications.md) · [Operator manual](../../manual/tasks-and-evidence.md#record-a-conversation) · [Feature backlog](../FEATURE_BACKLOG.md)

Keep the manual ledger focused on recording what people discussed, finding the relevant record, and following up. Preserve immutable recorded versions, source evidence, and separate Task and Owner Concern lifecycles. The workflow sends no messages.

## Batch 1 · Make the core paths reliable

| Slice | Change | Acceptance |
| --- | --- | --- |
| 1 · Scope and failures (C1, C5, C7) | Use one directory scope at a time. In a linked list, show that source instead of a competing property picker. Gate write actions with workspace capability, and distinguish loading, unavailable, and empty reads. | Every supported context can open the directory and filter within it without a 422. Clearing ordinary filters preserves source scope. Removing scope returns to the unscoped directory. A missing source has an exit, and a transient read has an in-place retry. A read-only user can browse without seeing write CTAs. |
| 2 · Draft edit and timestamps (C2, C3) | Make direction and channel part of the supported draft edit contract. Remove the Conversation event-time and zone controls and stale form defaults. Preserve the server-stamped instant, infer the property zone, and keep a follow-up Task's scheduling controls. | A draft Phone-to-Email or Inbound-to-Outbound change persists after a reload. Older unfinished input can resume without editable timestamp controls. Standalone, property-linked, and Intake-launched browser writes use the server recording time. Corrections preserve the original time and explicit API history remains supported. |
| 3 · Draft side effects and confirmation (C4, C11–C13) | Make **Record conversation** and **Save as draft** distinct actions. In draft mode defer Task creation and explain that it is available when recording. Explain independent contact creation. Provide a discard action for an unused saved Conversation draft with a dependency check. Share clear saved and recovered confirmations. | Saving notes creates no live Task. Recording creates at most one optional Task atomically, and a lost response recovers the original outcome. Both confirmations display one recording time, readable status and links to the saved conversation and any new Task. Discard never affects recorded entries, an existing Task, or retained source evidence. |

## Batch 2 · Make records easy to find and follow

| Slice | Change | Acceptance |
| --- | --- | --- |
| 4 · History and follow-ups (C6) | Keep current records in the default timeline, with an explicit Drafts and correction-history view. Label original and replacement links by destination. Surface relevant open Tasks from earlier versions on the current record with an origin label. | Through two corrections, only the latest is current. The original history, notes, and Task links remain readable, and showing inherited follow-ups never relinks or duplicates Tasks. |
| 5 · Named context and evidence (C8, C12) | Resolve typed contexts to their precise destinations. Add named pickers for missing targets with bounded paging, and show retained evidence type, date and correction relationship. | Property, rental, party, lease, issue, concern, rent period, receipt, renewal, Task and retained-source links open the intended records and support a sensible return. The evidence subject and message stay behind the audited source read. Retaining or opening evidence never creates or updates a Conversation. |
| 6 · Directory presentation and discovery (C9, C10) | Show subject, status, channel, participant names, recorded time and follow-up summary on cards. Keep body and contact snapshots in detail. Expose by-name participant and follow-up status filters. | Directory payload omits full message and contact values, and lists remain bounded without per-card reads. Active filters are visible and clearable. Local-date filtering, narrow layout, keyboard interaction, Back/Forward, and pagination preserve usable navigation. |

## Batch 3 · Restore end-to-end coverage

Update the focused Work and Intake tests in the same slices as their behavior changes. Use generated response types for fixtures. Assertions should reach the actual saved state, including after a refresh, so label changes cannot substitute for testing the transition. Update the manual when the revised entry, draft and correction flows ship.

| Validation area | Required proof |
| --- | --- |
| Happy paths | Playwright for direct recording, draft/edit/record, correction twice, named context links, and an optional Task during and after recording. |
| Invalid combinations | Scope/filter round trips, archived participants, missing contacts/sources, ambiguous property zones, unsaved draft Task input, and a saved draft with dependent records. |
| Retry and concurrency | Lost create/edit/record/correct replies reconcile the original result. Stale writes preserve input. Duplicate submit cannot create a second Conversation, Task or contact. |
| Rollback and persistence | Inject a Task or audit write failure and verify atomic publication. Reopen persisted drafts, corrections and Tasks after restart. Retain schema and encrypted backup/restore checks for any durable lifecycle change. |
| Read budgets and privacy | Confirm bounded summaries, selective cursors and no per-card queries. Assert list payload and global search omit body/contact content, while explicit record details still display snapshots. |
| Accessibility and permissions | Verify keyboard and narrow views, visible recovery feedback, contextual return and focus, and absence of mutation controls in a read-only workspace. |
