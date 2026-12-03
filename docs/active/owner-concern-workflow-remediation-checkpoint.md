# Owner concerns workflow checkpoint

## Delivered

| Stage | Changes |
| --- | --- |
| Intake and correction | Owner, property and eligible rental defaults, named lease participants, originating conversation selection, timed follow-up, candidate duplicate summaries and preserved input for independent review. |
| Directory | Active default, Home-based Needs action and Waiting, closed history, title search, advanced filters, property-scoped lease paging and batched next-task summaries. |
| Detail and closure | Recorded and current context, dedicated follow-up and conversation actions, task links at closure, lifecycle confirmations and named replacement links. |
| History and recovery | Timeline snapshots, latest-source comparison with renewed lifecycle confirmation, original attempt recovery and a direct link to a saved follow-up task. |

The [operator manual](../../manual/maintenance.md#owner-concerns) describes the UI. The [Owner Management guide](../modules/owner-management.md) describes the source boundary.

## Saved concern evidence

- Attach supporting documents from the saved concern and view or download available files. The Files upload retains its existing recovery and integrity checks.
- Search and select a recorded conversation connected to the concern’s property. The association is visible on both records. Retrying the same pair is safe. The concern keeps its original source and the conversation keeps its recorded content and original receipt.

## Adjacent findings

- The adjacent Task directory has an existing narrow-width status-filter overflow. Owner Properties has an existing browser-test expectation for an Ownership status combobox where the page renders checkboxes. Both are outside this change.

## Verification

| Area | Coverage |
| --- | --- |
| Source behavior | 95 Owner Management tests passed. Coverage includes lifecycle, rollback, duplicate detection, reconciliation, backup/restore and immutable receipt validation. |
| Browser | 15 focused Playwright tests passed. They cover named intake, effective ownership, conversation handoff, conditional filter order, scope, paging, saved results, duplicate review, closure, history and interrupted follow-up recovery. |
| Static validation | Python Ruff checks, frontend lint, formatting, type checking and generated contract checks. |

### Saved concern evidence validation

Three focused Playwright tests passed, including the existing maintenance evidence regression. Two Owner Concern integration tests and 21 Files recovery tests passed. Ruff, frontend lint, formatting, type checking and contract generation checks passed.

| Area | Focused coverage |
| --- | --- |
| Attachments | Upload, confirmation, return to the concern, download, unavailable content, invalid targets and workspace integrity validation. |
| Conversation search and linking | Scoped search, exclusion of unrelated conversations, transactional association, repeat after a lost reply, focus restoration, both record links, and original receipt replay. |

## Follow-up improvements

| Items | Delivered |
| --- | --- |
| 1–4 | Keep a replaced concern closed, share the governing task with Home, show full open-task count and recheck tasks at closure, and keep the entered deadline and zone through a property change and draft resume. Switching the display to the new property zone preserves the instant. |
| 5–8 | Remove the Files association and see recent removals in Attachment history. Unlink later-added conversations with a reason. Share conversation search across intake and saved concerns, carry directory context into intake, and offer Attach supporting file from the saved result. Executed, ended, and terminated lease records are eligible. Tenant selection still requires an effective participant. |
| 9–12 | Show the queue scope and allow clearing filters within the selected owner and property. Bind continuation to the filters and attention capture minute. Use one governing follow-up on Home, directory, detail, Property, and Owner reads. Show conversation channels, source roles, and evidence changes. Restore the draft and initiating link after viewing a duplicate. Show replacement and stale-record changes while preserving input. |

Supporting-file removal keeps the retained file. Conversation unlinking applies to the exact later-added association and keeps the original conversation, origin, and immutable receipts. The browser requires a fresh closure confirmation when open tasks change before submission.

### Follow-up verification

Passed 158 focused Python tests and 20 focused Playwright tests. The Python runs covered Owner Management and overview projections (111), Home composition and concern recovery (34), and Owner Concern endpoint contracts (13). The browser runs covered Owner Concerns and evidence (18) and Home collections and grouping (2).

| Area | Focused coverage |
| --- | --- |
| Lifecycle and persistence | Owner Management and overview tests cover replacement versus reopen, transaction rollback, audit history, immutable receipt replay, evidence link retries and restored workspace integrity. |
| Queue and intake | Focused Playwright tests cover Home and directory opening the same follow-up, named and scoped choices, duplicate review with focus restoration, deadline zone through resume, and the full open-task count with renewed closure confirmation after a task change. |
| Evidence | Focused Playwright tests cover upload, unavailable content, removing an attachment, retrying a lost conversation-link response, unlinking, and the resulting history. |
| Static checks | Ruff lint and formatting, ESLint, Prettier, TypeScript, OpenAPI and generated TypeScript contract checks, and the web build passed. |
