# Owner Concerns workflow follow-up

This follow-up covers 12 improvements to intake, triage, closure, correction, and evidence. See the [delivery checkpoint](owner-concern-workflow-remediation-checkpoint.md#follow-up-improvements) for the December 3, 2026 implementation and verification.

## First pass

| Gap | Recommended change and acceptance |
| --- | --- |
| A replacement and its predecessor can both return to active work | Once a correction creates a successor, replace the predecessor’s Reopen action with **View replacement concern**. Enforce the same rule in the lifecycle command and explain it on the record. Keep the predecessor’s reasons, files, conversations, and tasks accessible. For an archived property, explain why the concern cannot be reopened. Keep normal reopening available for closed concerns on active properties with no successor. |
| A directory card can point to a different task from Home | The queue uses Home’s attention rules to classify the concern, but the card independently picks a related task by date. Use the same governing task and urgency to produce both the bucket and next step. Show the action and deadline or waiting reason, with a direct task link. Distinguish ordinary related tasks from the explicit follow-ups that drive attention. |
| The close form can understate open work | The close form uses the bounded task preview rather than a total. Show the full active-task count, a short list of the most actionable items, and **View all open tasks**. Show waiting and follow-up dates when applicable. If this information is unavailable, say so. Closing still requires an intentional decision and leaves Tasks unchanged. |
| A follow-up can retain a date in a different property’s time zone | If a property changes after a deadline was entered, preserve the entered instant and show which time zone it was entered in. Make using the new property’s time zone an explicit choice. Use the same zone for interpreting and saving edits. Test Portland to Princeton through draft recovery as well as a normal save. |

References [Lifecycle rules](../../application/apps/server/app/modules/owner_management/application/service.py) · [Close form](../../application/apps/web/src/workflows/work-command.tsx) · [Task ranking and previews](../../application/apps/server/app/bootstrap/owner_concern_context.py) · [Home attention rules](../../application/apps/server/app/modules/owner_management/infrastructure/attention_reader.py) · [Intake](../../application/apps/web/src/workflows/concern-intake.tsx)

## Evidence and intake

| Gap | Recommended change and acceptance |
| --- | --- |
| Evidence attached in error cannot be corrected from the concern | Provide **Remove attachment from concern** through the existing Files archive-association workflow. Provide **Unlink conversation** for links added after recording, with a reason and an audit entry. Keep the file or conversation and its own history. Show an explanation and the owning correction path when the operator selects the original conversation or a link retained as part of the original record. Make retries safe. |
| The intake origin picker and saved-conversation picker find different records | Use shared subject search, date, channel, and eligibility messages. Intake should find a compatible owner message connected through a supported related record, such as a lease or rental. The saved-concern picker can continue to support recorded conversations from other participants for the same property. Clearly distinguish **Originating conversation** from **Linked conversation** and flag a superseded or unavailable selection before Save. |
| Intake drops useful context between entry points | Carry an eligible suite, lease period, and concern type into **Record concern** when already selected. Keep the narrative on changes. Explain why a saved choice became ineligible or was cleared. Confirm which lease statuses are eligible for new concerns about an earlier period before changing the picker. Align the UI with the source rule instead of relying on a submit-time rejection or silently broadening eligibility. |
| Adding evidence requires a separate trip after recording | Keep the successful concern confirmation and offer **Attach supporting file** and **View concern** directly from it. Show an upload failure against the existing concern so the operator can retry without first recreating it. Use the same confirmation and return for attachments started on the detail page. |

References [Concern evidence controls](../../application/apps/web/src/workflows/concern-evidence.tsx) · [Intake origin selection](../../application/apps/web/src/workflows/concern-intake.tsx) · [Conversation eligibility](../../application/apps/server/app/bootstrap/owner_concern_context.py) · [Saved result actions](../../application/apps/web/src/workflows/saved-command.tsx)

## Triage, detail, and history

| Gap | Recommended change and acceptance |
| --- | --- |
| Scoped queues need clearer feedback and stable navigation | Make the active queue and filters evident even when nothing matches. Offer a contextual reset and an explicit path to earlier results. Keep the page and focused row on return. When a waiting task becomes due, refresh its placement and next step consistently with Home. Bind continuation to the selected scope and time basis so an old page cannot silently continue a changed view. Validate the same behavior for conversation choices when a link is added elsewhere during paging. |
| The full detail page still makes the operator assemble the next step | Lead with the governing next action, deadline, waiting reason, or last decision. Use the same wording on Home, in the directory, and on Property and Owner previews. Group current context links with their relevant facts. Highlight actual differences, such as ended ownership, a changed lease, or changed occupancy. Keep the owner’s original account visible. Show a useful unavailable message if current data cannot be read. |
| Recent conversations and evidence history lack context | Show subject, channel, date, and status in recent rows. Mark the original conversation and its correction in that list and use clear links to both. Include the subject or filename and action in evidence history. Make plain-language change summaries visible and keep detailed before/after facts available when needed. |
| Correcting a concern or reviewing a duplicate can interrupt recovery | Preserve the form and return focus when opening a duplicate. Give a clear **Continue in existing concern** path. Show the actual context changes and the reason on a replacement, including after resume. If the original was reopened or replaced meanwhile, preserve input and offer the current concern or replacement. Bring up the fields that changed during stale review and request confirmation again for a consequential decision. |

References [Directory](../../application/apps/web/src/workflows/work.tsx) · [Context previews](../../application/apps/web/src/shared/context-reads.tsx) · [Detail](../../application/apps/web/src/workflows/work-records.tsx) · [Form review](../../application/apps/web/src/workflows/command.tsx)

## Focused acceptance

| Area | Cases to prove |
| --- | --- |
| Lifecycle and concurrency | Replacement versus reopen in both orders, archived property, active task overflow, a task changing during close review, stable immutable receipts, and transaction rollback if a new evidence correction fails. |
| Intake and queue | Same task and reason across Home, directory, and detail. Waiting becoming due. Owner/property/suite/lease changes and scoped return. Historical lease eligibility. Two-property time zones and saved-draft resume. |
| Evidence | Add and remove a supporting document while preserving original audit history. Link and unlink eligible conversations, reject invalid combinations, and safely retry after a lost response. Keep original and corrected sources accessible and verify links after backup restore. |
| UX and reads | Keyboard and narrow-screen use, stable focus on return, no matches versus read failure, and bounded paging without per-card record requests. Test concurrent item changes across pages and date-window rollover. |

Owner-submitted concerns and published replies stay in [PORTAL-002](PORTALS_IMPLEMENTATION_PLAN.md#portal-002--owner-slices). Follow-up Tasks, communications, files, and property status retain their existing owners. The current review does not propose automatic closure, automatic outbound messages, or a separate issue-management workflow for concerns.
