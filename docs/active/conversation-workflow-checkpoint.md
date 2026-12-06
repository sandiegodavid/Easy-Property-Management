# Conversation workflow delivery checkpoint

[Follow-up plan](conversation-workflow-follow-up.md) · [Original verification report](../ui/conversation-workflow-test-results-2026-12-06.md)

| Slice | Delivery |
| --- | --- |
| Scope and failures | Contextual directories use one source scope. Missing context and failed reads have retry or exit controls. Conversation write actions are gated by workspace capability. |
| Draft edit and timestamps | Draft direction and channel persist through the revisioned PATCH command. Conversation forms use the server-owned recording instant and keep scheduling controls for the optional Task. |
| Draft side effects and confirmation | A draft save cannot create a Task. The explicit discard command retains the draft in audit history and refuses drafts with linked Tasks. Normal and recovered confirmations share record and Task links. |
| Correction history | Current records are the directory default. Drafts, correction history and discarded drafts have explicit filters. Open Tasks from earlier versions appear on the current record with their origin. |
| Related records and evidence | The named related record picker supports rental units, lease renewals, rent, Tasks and retained sources. Retained evidence links show source type and date from the safe projection, plus a replacement link where available. Evidence contents are fetched when the operator opens the source. |
| Directory and discovery | Cards use compact metadata. The list reads participant names and Task counts in batches and omits message bodies and contact snapshots. The directory exposes participant and follow-up status filters. |
| End-to-end and manual | Updated targeted tests, operator instructions, generated contracts and the business-schema guides. |

## Verification

- **Backend:** 47 focused tests passed across Communications, Operator, Tasks, Maintenance and Owner Concerns. Coverage includes draft side effects, replay, correction lineage, validation, rollback, query budgets and encrypted restore.
- **Playwright:** All 16 selected tests passed on disposable workspaces with packaged assets. The final linked-record rerun passed both tests, including the new assertion that the linked Owner Concern stays readable after a Conversation draft is discarded.
- **Static checks:** ESLint, Prettier, TypeScript, Ruff lint and formatting, generated contract verification, and `git diff --check` passed.
- **Schema:** Draft discard is part of the greenfield Operator business baseline. The stable operation receipt and correlated audit snapshot are validated on readback.
