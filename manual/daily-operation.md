# Daily operation

[Manual contents](README.md)

## Sign in to a hosted workspace

Open the workspace address or invitation sent by your administrator. Choose **Sign
in** if prompted, then **Continue with Google** with the account associated with
your workspace. After verification, the workspace opens. On a trusted browser,
you can choose **Keep me signed in on this browser**.

Use the most recent invitation and select the Google account that received it. If the link has expired or the workspace is still unavailable, contact your administrator with the workspace name and the message you see. Keep the invitation link and sign-in codes private.

If sign-in expires while a form is open, **Renew sign-in** opens a separate window.
Complete sign-in there, then choose **Continue to workspace** in your original tab
and review any unfinished work. If your browser blocks the window, follow the
same-tab option after preserving any unsaved input. If access is still pending,
use the support contact on the sign-in screen.

## Begin and end the day

1. Open your hosted workspace URL or start a local workspace with [the supplied launcher command](installation.md#3-start-and-open).
2. Open **Home**. Check the scope, capture/checked times and any unavailable warnings.
3. Handle urgent work and overdue obligations first. Use View all when counts exceed the preview.
4. Review due follow-ups, Waiting without a scheduled follow-up, upcoming dates and appointments.
5. Record actual payments, spending, contacts and physical work. Review information gaps separately.
6. Before stopping, save substantial unfinished input and reconcile uncertain saves. Follow your backup routine.

## Navigate and find records

Properties and Owners open directories. **Tenants**, directly below Owners by default, opens the people and tenant directory for residential and office tenants and their shared contact details. Search/filter, open the intended record, then use contextual sections for its related information. Main navigation returns to a portfolio destination; contextual links preserve the selected Property/Owner. Check visible filters before recording anything.

Use the **← Back to …** link at the top of a detail or form page to return to its parent. When you arrived from a filtered list or a property, it returns to that context and restores your list position. A directly opened link returns to the normal parent instead. The first page opened from a sidebar menu does not need a back link.

Home and Settings remain available. Hidden destinations are under **More**. On **phones**, the bottom bar gives quick access to **Home**, your first three pinned destinations (**Properties**, **Money**, and **Maintenance** by default), and **More**, which opens a slide-up menu (swipe down on its header handle or tap Close to dismiss) with remaining and hidden destinations, **Settings**, **Unfinished forms**, backup status, feedback/invite links, and hosted sign-out actions. The mobile top bar keeps **Search** and **Tasks** at the top of the screen, and shows an **Unfinished forms** count badge whenever you have saved unfinished forms (`> 0`), while **Unfinished forms** is always reachable under **More**. On **tablets**, a single compact top bar keeps **Search**, **Tasks**, **Unfinished forms**, and **← Back to Home** in reach while the left icon rail starts collapsed (`64px`) to maximize reading space and expands to `220px` (as a swipe-left-to-close overlay drawer in portrait and docked in landscape), remembering your preference across reloads. In portrait tablet view, **Home** provides a quick-jump pill bar and 2-column filters; in wide landscape view, **Home** shows the scrollable Work queue alongside **Calendar** and **Information review** with **Money** and **Inventory** directly below. On mobile screens, directory and Home collection filters collapse into a compact bar with removable filter chips and a **Filters** sheet so you can adjust secondary criteria without losing your search text. Open **Search** with **Ctrl+K** or **⌘+K** (or the mobile search icon), type directly in **Search records** (press Enter / Search to run immediately), and use the match-count jump strip above results to jump straight to matching record groups. Search matches supported record metadata. Include archived records when needed. If a continuation expires or recorded sources change, use the offered Restart while retaining filters.

**Tasks** is available directly from the **Tasks** button in the **Home** header (`/tasks`) as well as contextual **Add task** links on Property Maintenance, Lease details, and Owner Overview. Conversations and Retained sources are available through contextual links or `/conversations`. For direct access, replace `/home` in your local URL with `/tasks`, `/conversations`, `/maintenance?tab=concerns`, `/tenants` or `/settings/recovery` as appropriate.

## Check workspace capacity

In **Settings**, select **View unit breakdown** to see all properties, regardless of directory filters. Expand a property to see which rentals count. A home or whole office counts once. Each active suite counts separately. Vacancy and ownership make no difference. Archived rentals and rentals at archived properties are excluded.

Hosted Settings shows available units or how far the workspace is over its limit. If the count is unavailable, select **Refresh workspace status**. Expand **Fair use and upload limits** for individual file limits. Check backup protection separately.

If a property or rental would exceed capacity, choose **Save draft and manage units**. After freeing space, select **Return to saved draft** or open **Unfinished forms**. Review the refreshed count and submit when ready. You can still edit or discard the draft.

Restoring a backup can put you over the limit. You can keep working with existing rentals. Home reminds you after seven days and Admin review is due after 30 days. Dismissing a reminder leaves the details in Settings.

## Expand an item

Click anywhere on its non-editable summary bar, including the text or chevron. Click again to collapse. With keyboard focus on the bar, Enter or Space toggles it. Inputs and action buttons are inside the expansion. Collapse does not save, discard, complete or change the record. More than one item can remain open.

## Read Home correctly

Home compares scheduled times in your browser's time zone. When a property's scheduling zone differs, the item also shows its source-local time. Detail pages use the saved scheduling zone; recorded and history timestamps use browser time. Date-only values keep their original dates.

| Section | Meaning and next step |
| --- | --- |
| Needs action | One action queue and count for urgent repairs, due and overdue rent, deposit work, due tasks, follow-ups, reminders, and other reviews. Open a row to work in the owning record. Standalone tasks without a due date appear under Needs review. Tasks already grouped with an active issue or owner concern count with that record. |
| Waiting | Explicitly awaiting a person/event. Verify whom/what and next follow-up; Not scheduled means no date is set. Waiting does not remove deadlines or urgency. |
| Upcoming | Future work in the selected 7/30/90-day horizon, including a future deposit deadline when the account has no immediate action. |
| Calendar and appointments | Recorded Maintenance appointments. Completion of an appointment does not resolve the repair. |
| Information review | Missing required information or review needs. Resolve the underlying record; acknowledgment cannot fill missing facts. |
| Money | Recorded activity for the exact displayed inclusive dates, not bank balance, profit or owner entitlement. Open the metric's contributing records. |
| Inventory | Vacant rentals and rentals with unknown occupancy in active properties. **View upcoming vacancies** lists the next recorded vacancy for each rental before it takes effect. Open a result to see availability and go directly to the matching rental. **View upcoming leasing openings** lists rentals by their planned leasing date. |

Home includes unresolved obligations on archived properties. All-properties scope also includes Tasks without a property; a property filter excludes those unlinked Tasks. Home provides a **Property** dropdown alongside horizon and money date filters; contextual links also preserve the selected property. Home and directory filters apply automatically: choices update immediately, and typed values and dates update after a short pause. There is no Apply or Search button. Correct an invalid date range or incomplete record ID to apply those filters.

The default money period is the full calendar month in your browser's local time zone; it is not month-to-date. Property business dates use their stored time zones. Cross-zone appointments show their zone. Different sections may have different captured times.

Home loads asynchronously; use Retry for a failed section. Checks for items needing action run on entry, focus, changes, due transitions and periodically while visible. New work can display **New items need attention**; use the offered update action while preserving your current form. Older lists and unavailable sources must not be read as an all-clear. No Dashboard cron or closed-app alert service is installed.

## Information review

Information review checks whether the app has enough recorded information for an area and whether it needs your review. It is not insurance or maintenance-service coverage. **Needs review** is an information prompt, not necessarily a property problem.

1. In the relevant Property/Owner workspace, choose an actionable area card or link such as **Review maintenance** or **Review occupancy**. The page is titled **Maintenance information review** or **Occupancy information review**. Property and Owner Overviews show only areas needing review or missing required information (and hide the section when nothing needs review).
2. Read the area, source facts and why it needs attention.
3. Correct missing records in their owning workflow, then refresh the area.
4. If manual review is requested, enter the allowed reason/date and submit the explicit review action.
5. Choose Not applicable only when the source rules offer it and the reason is true. Required gaps remain until the underlying records are corrected.

For **Review maintenance**, open the property and go to **Overview**. The card is under **Information review**.

In the **Properties** and **Owners** directories, a card shows review shortcuts only when information is missing or needs review. On owner cards, each shortcut identifies the property and rental unit. Choose a shortcut to open the relevant record or setup form. Open the property’s or owner’s **Overview** to see its full review section, including maintenance and recorded information.

The **Next step** action follows the missing information: unclassified occupancy or leasing status opens classification, missing rent schedules open rent synchronization, and missing deposit tracking opens deposit-account setup. Conflicting occupancy or lease/term records open the relevant records for review instead of assuming a new record is needed. **Not applicable** explains that no setup is needed and offers no creation shortcut. Maintenance review opens the property's issue list. Opening a form does not save changes; complete its normal review and confirmation steps, then return and refresh the information review.

A later relevant source change may require renewed review. Maintenance acknowledgment records your review time; it does not certify that no physical issue exists.

## Save, resume and correct

A saved **unfinished form** is input, not an official record. An official Lease/Inspection/settlement draft is a separate stored draft and still does not mean execution/finalization/approval.

Forms autosave incomplete input automatically and show saving, saved, or failed feedback (with **Retry saving unfinished form** if a save fails). Use **Save and close** to confirm the saved input before returning to **Unfinished forms**. **Discard…** removes unfinished input after confirmation; it does not delete an existing property, payment, lease, or other official record. Files and credentials must be selected/entered again after restart; when resuming an unfinished draft that included a mobile camera photo, choose **Clear saved file and choose another** (or **Clear saved files and choose others** on Retained sources) to pick a new photo while keeping the rest of your entered fields. If a submission is in **Check submission** (`outcome_unknown`) state, keep the original exact file for verification before starting a fresh upload.

The list groups **Check submissions** before **Continue editing** and shows a recognizable property name or task title when available. **Continue editing** opens retained input and, in a hosted workspace, automatically acquires available editing access. If another editor owns it, the form explains the restriction and offers explicit **Take over editing**; it never takes over automatically.

Submission validates required values and combinations first. Property address/time-zone lookup runs before a submission is prepared; lookup failure does not mean that an address is invalid. Correct the address or select **Property time zone (optional override)**. A definitive validation rejection keeps the input editable.

An interrupted submission shows **Check submission**, **Discard…**, and **Fix and continue**, with submitted information available to view. **Check submission** looks for the original result without resubmitting. A completed result opens its original confirmation. **Fix and continue** closes an uncommitted old request before reopening its input, so a delayed copy cannot create a duplicate. **Discard…** first checks for a completed record, then safely closes an uncommitted request before discarding input. If external file/credential/provider effects cannot be resolved safely, the form remains visible with an explanation; it is never silently discarded.

After a successful create or edit, the form is replaced by a readable confirmation showing what was saved. Use **Back to property**, **Back to tenant**, or the corresponding item button to open its current page. Property forms no longer take you there automatically. An embedded form shows its confirmation in the same section. Technical operation IDs and revisions are not shown in these confirmations; sensitive ID numbers remain hidden until you choose to reveal them. If saved details cannot load, retry that read—do not save again. An unresolved save keeps its recovery controls until the outcome is confirmed.

If a save outcome is unknown, use **Check submission** before considering **Retry same submission**. Do not start a second payment/issue/form to work around uncertainty. If another window changed the source, review its latest version while retaining edits. See [troubleshooting](troubleshooting.md).

Use Edit for supported mutable context; use Correct, Void, Replace or Archive when the record requires history. Deleting a Task does not erase its prior command history. Financial corrections never mean silently rewriting a settled receipt.
