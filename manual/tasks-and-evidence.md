# Tasks, conversations and evidence

[Manual contents](README.md)

## Create and work a Task

Task details show deadlines and follow-ups in their saved scheduling zone, normally the property's zone. Reminder queues and details use the related property’s zone when there is exactly one related property. Otherwise they use your browser’s zone. Home's combined schedule uses your browser's time and also shows source-local time when different. Recorded, updated and history times use your browser's zone. All-day dates stay on their original calendar day.

Open **Tasks** using the **Tasks** button in the **Home** header (`/tasks`), or use a contextual **Add task** link on Property Maintenance, Lease details, or Owner Overview (which pre-fills the related record).

On **Tasks**, use **Create task** in the header to add a new task:

1. Enter a **Title** (required).
2. Optionally pick a **Due date** using the date field or quick presets (**Today**, **Tomorrow**, **+3 days**, **+7 days**, or **Clear**). Selecting a date creates an all-day deadline in the default time zone. Open **Exact time & time zone** to set a timed deadline or override the time zone.
3. Optionally set **Priority**, **Notes**, and **Related record** (Property, Lease, Maintenance issue, Owner, or Tenant). New deadline, reminder, and follow-up time inputs default to the related property's time zone when linked; otherwise they use your browser's time zone. Saved or explicitly selected zones stay unchanged when editing or resuming a form.
4. Save and review the resulting Task.

On **Tasks**, choose one or more statuses, or select **Waiting / Follow-ups**. Use priority, due period or follow-up state, and **Filter by related record** to narrow the list. Completed and cancelled history appears newest first by outcome date when only those statuses are selected.

Choose **Complete** on a task card or **Complete task** on its detail page to review the action and optionally enter an outcome note before saving. Completing a task leaves its linked repair, concern, or lease obligation unchanged. If a submission needs checking, use **Check submission** to look up the original result. **Delete** is available on open tasks once the app verifies that there are no pending or acknowledged reminders. Use **Cancel task** when you want to keep its history.

## Waiting and follow-ups

Use **Mark as waiting** (or **Update waiting**) inside the **Waiting and follow-up** card on the Task detail page. Name the person or event and, if useful, an exact follow-up time and zone. Saving replaces the waiting context; recheck every field before saving.

**Follow-up time** uses an editable calendar/time picker in the selected time zone. Changing the time zone shows the same instant in that zone; editing the displayed clock time changes the follow-up. Times skipped by daylight saving are rejected without losing your input.

Use **Reschedule follow-up** to change the date, or choose **Remove follow-up date** to keep the waiting context without a schedule. **Clear waiting** removes waiting with confirmation; it does not acknowledge or dismiss reminders.

Due follow-ups become actionable at their exact instant; a future time today remains scheduled. An overdue Task can remain overdue while waiting. Completing or cancelling clears waiting; reopening does not recreate old waiting or reminders.

## Reminders

Use **Add reminder** in the **Reminders** card header on the Task detail page to schedule a reminder with its own time. The **Due reminders** list above Tasks opens the exact reminder and remembers the page when you return. On Task detail, use **Show reminders** to see scheduled and due reminders, history, or all reminders. Acknowledge or dismiss an individual reminder to remove it from the due queue. Reminder state, Task deadline, and waiting follow-up are three separate concepts. Deferring follow-up cannot erase an actual deadline. Current reminders require the application to be running; do not assume phone, email, or closed-app alerts.

The saved reminder confirmation and Task reminder details use the related property's time zone, even when the Task deadline uses a different zone. Reopening a checked submission uses the same display rule. Without a related property, they use your browser's zone.

## Record a conversation

1. Open **Conversations** (`/conversations`) or the related record's conversation link.
2. Choose the channel, add up to 50 participants by name, and enter a subject and notes. You can link up to 50 records. Add any relevant records under **Related records**. The app records the time automatically and uses the linked property's time zone.
3. Choose **Record immediately** to save a completed interaction. Add a follow-up Task in the same form if one is needed, or create it from the saved conversation.
4. Choose **Save as draft** to finish later. Filter the directory to **Drafts** to edit, record, or discard a saved draft. You can add a follow-up when recording. A newly created contact profile is saved independently of the draft.
5. Choose **Correct record** and explain what changed. The corrected entry keeps the original recording time. Open follow-ups from earlier versions count toward the current conversation and appear in task status filters. Use **Next follow-ups** to see more than 50. Each task stays linked to its original conversation. Find previous versions under **Correction history**.

This is a manual ledger. Recording an email, call or message does not send it, fetch a mailbox or confirm delivery.

## Retain source evidence

Open **Conversations → Retained sources** (`/conversations?intake=true`). These are preserved imported messages, transcripts and files, separate from the conversation ledger.

- **Retain source:** enter the actual source channel, occurrence context, participants and retained content. Describe provenance truthfully; a pasted item is not automatically authenticated external delivery.
- **Import source evidence:** select the supported evidence files/content and preserve their ordered roles. This is not Excel/property import.
- **Correct source:** correct retained evidence through a new retained revision with an explanation.
- **Supersede source:** record the explicit replacement lineage after reviewing both records.
- **Dismiss source:** record the supported no-further-attention decision; it does not erase evidence or resolve an issue.
- **Reopen source:** reopen under the source lifecycle rules when review is required again.

Use available filters and bounded Next pages. Open full evidence through its source record; content can be unavailable if the required audit cannot be recorded. Review duplicate candidates and retained revisions/history before submitting another source. Failed/superseded records preserve history and guard unsupported changes.

Retaining evidence does not automatically create a Maintenance issue or recorded conversation. Create the required manual record explicitly and use supported links; AI proposal approval and assistant ingestion are separate capabilities.

## Attach, inspect and archive files

1. Start from the actual Lease, issue, expense, deposit, owner report or Inspection observation.
2. Choose its Attach action, select an existing file or use **Take a photo** on mobile/tablet devices (which opens the rear camera), and review purpose/context.
3. Wait for the file result. If the business record saved but upload failed, retry only evidence.
4. Open metadata/history and download only when content is available. Hosted R2 audio and video attachments support in-place seeking (`Range` streaming). For inspection photos that a browser cannot preview inline (such as iPhone HEIC/HEIF), Stedana displays a labeled fallback card with a direct download link; other attachment lists display file metadata with a direct download link.
5. Archive the association with required reason/confirmation when incorrect or no longer active. This is not a general permanent-delete action.

**Upload limits and allowed file types:**
- **Hosted workspaces (fair-use limits):** **25 MB** for email (`.eml`, `.msg`), **50 MB** for images (JPEG, PNG, WebP, HEIC/HEIF, TIFF), documents (PDF, TXT, CSV, Office documents), and audio, and **100 MB** for video (MP4, MOV, WebM). Raw archives (`.zip`, `.tar`, `.7z`), executables, `.svg`, and `.html` are rejected, and file bytes are verified against the declared type.
- **Local development and demo environments:** 50 MiB upload ceiling under `files/managed/`.

After a hosted restore, files still awaiting full integrity verification appear under **Settings → Protection and recovery → Restored evidence status**, where you can run **Verify pending evidence**. Contact support before replacing any file reported `missing` or `quarantined`.

Do not place files manually into managed `files/` or edit database rows. Recovery saves the expected name, size, and hash. Reselect the original file after restart. Use the file actions on the source record for evidence and installer commands for local workspace administration.
