# Tasks, conversations and evidence

[Manual contents](README.md)

## Create and work a Task

Task details show deadlines and follow-ups in their saved scheduling zone, normally the property's zone. Reminder details use the related property's zone; unlinked reminders use your browser's zone. Home's combined schedule uses your browser's time and also shows source-local time when different. Recorded, updated and history times use your browser's zone. All-day dates stay on their original calendar day.

Open **Tasks** using the **Tasks** button in the **Home** header (`/tasks`), or use a contextual **Add task** link on Property Maintenance, Lease details, or Owner Overview (which pre-fills the related record).

On **Tasks**, use **Create task** in the header to add a new task:

1. Enter a **Title** (required).
2. Optionally pick a **Due date** using the date field or quick presets (**Today**, **Tomorrow**, **+3 days**, **+7 days**, or **Clear**). Selecting a date creates an all-day deadline in the default time zone. Open **Exact time & time zone** to set a timed deadline or override the time zone.
3. Optionally set **Priority**, **Notes**, and **Related record** (Property, Lease, Maintenance issue, Owner, or Tenant). New deadline, reminder, and follow-up time inputs default to the related property's time zone when linked; otherwise they use your browser's time zone. Saved or explicitly selected zones stay unchanged when editing or resuming a form.
4. Save and review the resulting Task.

On the **Tasks** list, switch between **All tasks**, **Waiting**, and **Completed**, or click **Overdue**, **Due today**, and **Next 7 days** summary chips to focus by deadline. Due reminders appear in an inline strip above the list. On a Task detail page, use the primary actions (**Complete task**, **Start**, **Edit**, **Cancel task**, **Delete**, or **Reopen task**) in the summary panel. Completing a Task records your outcome note and never resolves a linked repair, concern, or Lease obligation.

## Waiting and follow-ups

Use **Mark as waiting** (or **Update waiting**) inside the **Waiting and follow-up** card on the Task detail page. Name the person or event and, if useful, an exact follow-up time and zone. Saving replaces the waiting context; recheck every field before saving.

**Follow up at** uses an editable calendar/time picker in the selected time zone. Changing the time zone shows the same instant in that zone; editing the displayed clock time changes the follow-up. Times skipped by daylight saving are rejected without losing your input.

Use **Reschedule follow-up** to change the date or explicitly remove it (removing the date retains the label and shows **Follow-up not scheduled**). **Clear waiting** removes waiting with confirmation; it does not acknowledge or dismiss reminders.

Due follow-ups become actionable at their exact instant; a future time today remains scheduled. An overdue Task can remain overdue while waiting. Completing or cancelling clears waiting; reopening does not recreate old waiting or reminders.

## Reminders

Use **Add reminder** in the **Reminders** card header on the Task detail page to schedule a reminder with its own time. Acknowledge or dismiss individual reminders as appropriate. Reminder state, Task deadline, and waiting follow-up are three separate concepts. Deferring follow-up cannot erase an actual deadline. Current reminders require the application to be running; do not assume phone, email, or closed-app alerts.

The saved reminder confirmation and Task reminder details use the related property's time zone, even when the Task deadline uses a different zone. Reopening a checked submission uses the same display rule. Without a related property, they use your browser's zone.

## Record a conversation

1. Open **Conversations** (`/conversations`) or the related record's conversation link.
2. **Create conversation** with participants, channel, time zone, summary/details and correct property/lease/rent/issue context. The time is recorded automatically when you save; editing or correcting the conversation keeps that original time.
3. Edit a draft while it remains a draft.
4. **Record conversation** when it represents a real completed/received contact.
5. Use **Correct recorded conversation** with a reason for later correction; retain history.
6. Add a related follow-up Task where needed.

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
2. Choose its Attach action, select the file and review purpose/context.
3. Wait for the file result. If the business record saved but upload failed, retry only evidence.
4. Open metadata/history and download only when content is available.
5. Archive the association with required reason/confirmation when incorrect or no longer active. This is not a general permanent-delete action.

Do not place files manually into managed `files/` or edit database rows. Recovery saves the expected name/size/hash, not bytes; reselect the original file after restart. Use the available contextual file actions for evidence and installer commands for workspace administration, not the general Property Documents placeholder.
