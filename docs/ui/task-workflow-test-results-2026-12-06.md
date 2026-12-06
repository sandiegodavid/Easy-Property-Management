# Task workflow verification · December 6, 2026

Audited checkout `36c54c02` using the packaged local app, focused pytest and Playwright suites, and a separate Chromium session on a disposable synthetic workspace at `http://127.0.0.1:18747`. Paths below use synthetic fixture placeholders. No hosted workspace or existing operator data was used.

## Branch matrix

| Branch | Evidence and result |
| --- | --- |
| Create, edit and resume | Chromium saved and resumed a standalone form, created an all-day Task (201), and cleared its deadline while editing (200). The backend covers validation, idempotency, stale revisions, context coherence, and durable creation receipts. |
| Deadline modes and time zones | Backend covers no deadline, all-day and exact deadlines, local day boundaries, and attention transitions. Browser passed reminder zone inference through rental, lease, issue, concern, and Conversation. Directory displayed an all-day task as midnight and a reminder in the deadline's zone. |
| Find work and page through it | Browser exercised priority, due period, waiting and contextual scope. Independent mixed-status fixture reproduced a false empty first page. Task counts and reminder preview use portfolio-wide data. |
| Start, Complete, Cancel and Reopen | Domain and HTTP status rules, replay, stale revisions and terminal waiting/reminder cleanup passed in the backend suite. Chromium confirmed cancellation retains its outcome note (200) and reopen returns the Task to Open (200). The browser reproduced direct row completion and a lost Start response. |
| Delete and recover | Backend covers tombstones, receipt recovery and transactional cleanup. Chromium confirmed an eligible delete (200) and a subsequent 404. The browser also exposed a Delete button when reminder eligibility was unknown (T14). |
| Waiting · set, replace, reschedule, remove date and clear | Backend covers the full state matrix, exact transitions, independent deadlines/reminders, bounded follow-up counts and stable snapshot cursors. Chromium saved undated waiting with HTTP 200, retained the deadline, and independently removed a scheduled follow-up without clearing the waiting label. Reschedule displayed generic controls (T13). |
| Reminders · add, acknowledge and dismiss | Backend covers command validation, reminder independence, historical outcomes and terminal dismissal. Chromium confirmed related-property time in detail, created a reminder with HTTP 201, acknowledged a reminder while the Task stayed Open, dismissed another while leaving waiting intact, and reproduced a failed reminder read with no retry. |
| Linked source handoffs | Property, rental, lease, Maintenance issue, Owner Concern and Conversation were exercised or inspected. Task → Conversation was independently reproduced as a dead end. A full browser round trip for every supported source type is still needed. |
| Recovery, permissions and outages | Backend exercised same-key replay, concurrent edits, rollback, encrypted restore and query budgets. Browser reproduced the missing receipt path on inline Start. Read-only mutation rules and degraded-state presentation were reviewed in source. |

[Delivery checkpoint and regression results](../active/task-workflow-checkpoint.md)

## Findings and recommendations

### T1 · Complete on the card bypasses the completion form

1. Open `/tasks?entityType=property&entityId=<property>` with an active Task.
2. Click **Complete** on its card.

**Expected.** Open the confirmation and optional outcome-note flow used on detail.  
**Actual.** The click submitted `POST /api/tasks/<id>/complete` with confirmation already set. HTTP 200 persisted `completed` and a null outcome note. There was no confirmation or outcome field. Use a single completion flow from list, detail and Home with a return to the originating view. [Card action](../../application/apps/web/src/workflows/task-controls.tsx#L21)

### T2 · Active and multi-status views can show false empty pages

1. Link at least 25 earlier-deadline completed Tasks and a later-deadline active Task to the same property.
2. Open the default scoped Task list, then click **Next tasks**.

**Expected.** The first page contains the first matching active Tasks, or shows an authoritative empty state.  
**Actual.** The first page said “No tasks match these filters” and the later page contained the open Task. The server paginated all statuses and the browser filtered the page locally. Submit the full selected status set to the existing backend filter before pagination. [List query](../../application/apps/web/src/workflows/work.tsx#L423), [client filtering](../../application/apps/web/src/workflows/work.tsx#L858), [server status filtering](../../application/apps/server/app/modules/tasks/application/service.py#L228)

### T3 · Inline actions lose their recovery identity

1. Open an active Task and click **Start**. In the test harness, let the server process the POST and abort only the browser response.
2. Retry Start from the unchanged page.

**Expected.** Check the original submission or retry its original key, then show the updated state.  
**Actual.** The first POST returned 200 at the server and moved the task to In progress. Chromium showed `net::ERR_FAILED` and “Failed to fetch.” The next click issued a second POST and got HTTP 409 with “Task changed. Refresh before retrying.” The same new-key pattern is used by other inline transitions and reminder actions. Apply durable reconciliation to each inline action and refresh affected Task, reminder, source and Home reads when it resolves. [Detail transitions](../../application/apps/web/src/workflows/work-records.tsx#L1408), [reminder transitions](../../application/apps/web/src/workflows/work-records.tsx#L1644), [card transitions](../../application/apps/web/src/workflows/task-controls.tsx#L21)

### T4 · Task → Conversation has no usable source link

1. Open `/tasks?record=task&id=<conversation-linked-task>`.
2. Inspect **Related communication** in Task details.

**Expected.** Show the source subject as a link to the Conversation with a contextual return.  
**Actual.** Detail showed “Related communication: communication” with no link. Fill in this missing shared resolver, cover other backend-supported types, and give unavailable sources a meaningful label and retry where applicable. [Related-record resolver](../../application/apps/web/src/workflows/task-related-record.tsx#L230), [Task detail](../../application/apps/web/src/workflows/work-records.tsx#L1469)

### T5 · Reminder times disagree between the queue and detail

1. Create a Task linked to an Eastern property with a Pacific deadline override. Add a due reminder.
2. Compare the reminder in `/tasks` with the same reminder under the Task’s Reminders heading.

**Expected.** Use a consistent reminder time-zone rule. The Task deadline keeps its independent scheduling zone.  
**Actual.** The summary used Pacific and detail used Eastern for the same instant. Without a deadline, the summary can choose the unrelated follow-up zone instead. Use the owning property zone for Task reminder presentation, with the documented browser fallback for unlinked or ambiguous sources. Supply the necessary data in a bounded read. [Summary formatter](../../application/apps/web/src/workflows/work.tsx#L1216), [manual](../../manual/tasks-and-evidence.md#reminders)

### T6 · Reminder previews strand entries and offer no direct jump

1. Create eleven due reminders on a single active Task, then open Tasks.
2. Compare the count to the linked entries, then follow a reminder link.

**Expected.** Identify the reminder, link to it directly, and offer a route to the full queue.  
**Actual.** The strip reported twelve including one seeded reminder, showed ten links, and offered no way to reach the rest as a queue. Multiple links showed the same Task title and all opened its top. Detail separately caps history at 100 and cannot page further. Provide a paginated reminder view, anchor directly to each reminder, and distinguish scheduled, due, acknowledged, dismissed and historical entries. [Preview](../../application/apps/web/src/workflows/work.tsx#L1216), [detail cap](../../application/apps/web/src/workflows/work-records.tsx#L1635)

### T7 · All-day tasks display a fabricated midnight on cards

1. Open Tasks with an all-day deadline set for January 2.
2. Compare the card and record.

**Expected.** “Jan 2, 2027 · All day” or equivalent on both surfaces.  
**Actual.** The card showed “Jan 2, 2027, 12:00 AM · America/Los_Angeles”. The detail correctly showed the calendar date. Share the deadline presentation across cards, Waiting, detail and confirmations. [Task card formatter](../../application/apps/web/src/workflows/work.tsx#L1085), [detail formatter](../../application/apps/web/src/workflows/work-records.tsx#L39)

### T8 · Task status and due reminders overflow on mobile

1. Open Tasks with due reminders and reduce the viewport to 390px.
2. Check document width and tab through the status and reminder controls.

**Expected.** The page fits the viewport in both themes, while controls remain individually reachable.  
**Actual.** The responsive Playwright check found horizontal overflow in the status group, labels and reminder strip. Wrap status choices and render reminders as individually readable rows. [Status and reminder layout](../../application/apps/web/src/workflows/work.tsx#L1183), [responsive check](../../application/apps/web/tests/work.spec.ts#L185)

### T9 · Task, reminder and summary reads have inconsistent recovery

1. Open a Task and make the reminder read return HTTP 503.
2. Review the reminder section after the failure. Compare the directory, detail and summary failure branches.

**Expected.** Distinguish loading, empty, unavailable and stale states with an in-place retry. A failed subread leaves the other data usable.  
**Actual.** The reminder section reported unavailability without Retry. A separate simulated HTTP 503 on `GET /api/tasks/summary` left the directory usable but showed no summary warning. Source inspection shows the Task detail has no equivalent to Retry conversation. The directory has its own retry. Add local recovery to each failing read. [Detail error branch](../../application/apps/web/src/workflows/work-records.tsx#L192), [reminder branch](../../application/apps/web/src/workflows/work-records.tsx#L1691), [summary branch](../../application/apps/web/src/workflows/work.tsx#L1214)

### T10 · The Task directory needs a coherent filtered queue

The UI offers Priority and Due period, and only exposes related scope as a clear button when it came through the URL. The scoped browser probe still showed an unscoped reminder from another property. The counts in the deadline picker come from the same portfolio-wide summary, even with status, priority or source filters applied. Provide a named source filter and visible scope, label any global counts explicitly or align them with the filtered list, and add Previous/Next navigation with a fresh-start path when a follow-up cursor expires. Make completed and cancelled history easy to find by outcome date rather than inherited due-date ordering. [Task filters](../../application/apps/web/src/workflows/work.tsx#L739), [paging](../../application/apps/web/src/workflows/work.tsx#L1028), [directory sorting](../../application/apps/server/app/modules/tasks/infrastructure/unit_of_work.py#L129)

### T11 · Waiting, deadline and reminder actions need clearer consequences

Make waiting context, next follow-up, and the original deadline visible as separate facts on task cards and in the Waiting queue. The ordinary cards show priority, date and source but omit waiting state and deadline urgency. Detail offers direct Clear waiting and Reopen, while those operations can clear scheduling or retain only historical facts. Explain these consequences before consequential actions, distinguish **Remove follow-up date** from **Clear waiting**, and use visible confirmation feedback. Collapse reminder history and keep the next actionable reminder prominent. [Task facts](../../application/apps/web/src/workflows/work.tsx#L1085), [Waiting queue](../../application/apps/web/src/workflows/work.tsx#L880), [Task detail actions](../../application/apps/web/src/workflows/work-records.tsx#L1489), [waiting invariants](../modules/tasks.md)

### T12 · Restore the browser contracts and align documentation

The current browser expectations and module guide still describe old quick add, confirmation checkboxes or obsolete labels. Update coverage to use the real controls and assert persisted states, valid return URLs, focus and cursor behavior. Preserve the independently reproduced defects as regression tests. Exercise read-only scopes and repeat time-dependent cases without relying on server-machine local time. There is no shipping snooze command. Keep snooze out of the existing workflow contract unless it is separately designed. [Task design](../active/TASK_WORKFLOW_UI_DESIGN.md), [module guide](../modules/tasks.md), [manual](../../manual/tasks-and-evidence.md)

### T13 · Task actions bypass the dedicated scheduling editors

1. From Task detail, open **Reschedule follow-up** on a waiting Task, then open **Add reminder**.
2. Review the date, zone and action labels.

**Expected.** Use one Task scheduling editor with intentional date-removal controls, readable labels and quick choices where appropriate.  
**Actual.** The routed form showed **Clear follow up**, **Follow up at** and **Follow up timezone**. Add reminder accepted an exact time but did not offer the **In 1 hour** control present in the dedicated editor. The Work route supplies its own generic renderer for these actions. Consolidate the renderers and test the normal detail entry points. [Work form override](../../application/apps/web/src/workflows/work-command.tsx#L949), [dedicated editors](../../application/apps/web/src/workflows/task-fields.tsx#L216)

### T14 · Delete readiness guesses from a possibly incomplete reminder list

1. Open an Open Task whose reminder read returns HTTP 503.
2. Compare it with a reopened Task that retains an acknowledged reminder.

**Expected.** Show whether Delete is available and why, with a retry if eligibility is unknown. Preserve the option to cancel or keep history.  
**Actual.** Delete was offered during the outage and silently hidden on the reopened record with the acknowledged reminder. The UI guesses using up to 100 reminder rows. The backend correctly checks all non-dismissed reminders before committing a delete. Use that authoritative readiness in the UI and explain why Cancel may be the available alternative. [Delete button](../../application/apps/web/src/workflows/work-records.tsx#L1591), [server prerequisite](../../application/apps/server/app/modules/tasks/application/mutations.py#L175)

## Focused test results

- Backend: **124 passed** in the Task module, including durable receipts, cursor boundaries, backup and restore, and mutation rollback.
- Browser: **20 passed, 17 failed** across Work, Home workflows and property time-zone tests. A failed test stops at its first failed assertion. The independent probes above establish the behavior where older selectors stopped early. See the [follow-up plan](../active/task-workflow-audit-follow-up.md).

Independent probes produced the expected simulated network error, stale 409 and reminder 503, with no uncaught browser page errors. The 409 and 503 evidence above refers to synthetic records. No hosted behavior was exercised.

Both Playwright servers and the separate audit server stopped after testing. The repository changes from this audit are documentation only.

### Browser execution matrix

| # | Test | Result | First failure or observation |
| --- | --- | --- | --- |
| 1 | [Home Task actions reload current state, retain input on conflict, reconcile one lost result and keep return context](../../application/apps/web/tests/home-workflows.spec.ts#L77) | Fail | Expected retired Home row button. Current preview uses a link. |
| 2 | [grouped previews count linked tasks once and open the owning issue](../../application/apps/web/tests/home-workflows.spec.ts#L137) | Pass | — |
| 3 | [Home Owner review actions persist independently of Finance and linked follow-up Tasks](../../application/apps/web/tests/home-workflows.spec.ts#L437) | Pass | — |
| 4 | [new appointment and issue follow-up use the property zone instead of the browser zone](../../application/apps/web/tests/property-time-zones.spec.ts#L6) | Pass | — |
| 5 | [task property selection changes only the default and recovered overrides remain unchanged](../../application/apps/web/tests/property-time-zones.spec.ts#L49) | Fail | Expected Title (required). Current label is Title. |
| 6 | [reminder detail uses the related property zone even when the task has no deadline](../../application/apps/web/tests/property-time-zones.spec.ts#L89) | Pass | — |
| 7 | [task reminders and follow-ups resolve the property through space](../../application/apps/web/tests/property-time-zones.spec.ts#L113) | Pass | — |
| 8 | [task reminders and follow-ups resolve the property through lease](../../application/apps/web/tests/property-time-zones.spec.ts#L113) | Pass | — |
| 9 | [task reminders and follow-ups resolve the property through maintenance_issue](../../application/apps/web/tests/property-time-zones.spec.ts#L113) | Pass | — |
| 10 | [task reminders and follow-ups resolve the property through owner_concern](../../application/apps/web/tests/property-time-zones.spec.ts#L113) | Pass | — |
| 11 | [conversation-linked task uses its property's zone](../../application/apps/web/tests/property-time-zones.spec.ts#L173) | Pass | — |
| 12 | [conversation-linked task uses browser zone for multiple properties](../../application/apps/web/tests/property-time-zones.spec.ts#L173) | Pass | — |
| 13 | [Task summary reminders use browser time and expanded follow-ups use their saved zone](../../application/apps/web/tests/work.spec.ts#L7) | Fail | Expected retired due-reminder card markup. |
| 14 | [Task summary panels distinguish undated and all-day deadlines without boolean fact dumps](../../application/apps/web/tests/work.spec.ts#L89) | Fail | Expected badges inside the panel. They now sit in the record header. |
| 15 | [Task directory shows readable responsive cards](../../application/apps/web/tests/work.spec.ts#L185) | Fail | Confirmed horizontal overflow at 390px (T8). |
| 16 | [Task creation uses original recovery identity and saved forms survive reload](../../application/apps/web/tests/work.spec.ts#L881) | Fail | Timed out waiting for draft save while using the old Title locator. Independent save and resume passed. |
| 17 | [Waiting replacement and date removal retain deadline, reminder and unscheduled context](../../application/apps/web/tests/work.spec.ts#L954) | Fail | Expected separate Clear follow up at control. |
| 18 | [Waiting reschedule lost response recovers one overdue follow-up without resolving the Task](../../application/apps/web/tests/work.spec.ts#L1020) | Fail | Expected separate Clear follow up at control. Lost reschedule was not exercised by this test. |
| 19 | [Task priority and due filters combine with context and preserve cursor pages](../../application/apps/web/tests/work.spec.ts#L1059) | Fail | Expected Next work page. Current button is Next tasks. |
| 20 | [Task quick add preserves optional input and explicitly clears a deadline](../../application/apps/web/tests/work.spec.ts#L1134) | Fail | Expected retired Quick add task entry. |
| 21 | [Task row completion requires confirmation and terminal history shows the retained outcome](../../application/apps/web/tests/work.spec.ts#L1202) | Fail | Expected retired row disclosure. Independent probe confirmed one-click completion (T1). |
| 22 | [Reminder acknowledgement and Task completion are separate and recoverable](../../application/apps/web/tests/work.spec.ts#L1264) | Fail | Timed out in reminder workflow. Independent add, acknowledge and complete passed. |
| 23 | [two task editors keep a stale tab’s edits through explicit source review](../../application/apps/web/tests/work.spec.ts#L1294) | Pass | — |
| 24 | [appointment rescheduling and follow-up filtering preserve independent issue state](../../application/apps/web/tests/work.spec.ts#L1767) | Fail | Expected old Maintenance Active follow-up Task filter after rescheduling. |
| 25 | [Conversation draft, optional follow-up and correction retain separate original records](../../application/apps/web/tests/work.spec.ts#L2095) | Pass | — |
| 26 | [lost manual recording response recovers one communication and one follow-up](../../application/apps/web/tests/work.spec.ts#L2309) | Pass | — |
| 27 | [Owner concern resolution preserves claim context and independent follow-up](../../application/apps/web/tests/work.spec.ts#L2651) | Pass | — |
| 28 | [Work directory failures remain unavailable while Task summary can succeed](../../application/apps/web/tests/work.spec.ts#L2735) | Fail | Expected retired summary heading. The browser showed the current Due reminders strip. |
| 29 | [Lost concern follow-up recovers one Task while recorded conversation history remains independent](../../application/apps/web/tests/work.spec.ts#L3442) | Pass | — |
| 30 | [Task start, cancellation, reopening and deletion require explicit independent commands](../../application/apps/web/tests/work.spec.ts#L3507) | Fail | Expected old confirmation label. Independent cancel, reopen and eligible delete passed. |
| 31 | [Task pages preserve contextual membership without gaps or duplicate records](../../application/apps/web/tests/work.spec.ts#L3583) | Fail | Expected Next work page. Current button is Next tasks. |
| 32 | [Narrow Task actions are keyboard accessible without hiding their deadline](../../application/apps/web/tests/work.spec.ts#L3651) | Fail | Expected Set waiting context. Current entry is Mark as waiting. |
| 33 | [Task deletion evicts detail and reminder queries before refreshing the directory](../../application/apps/web/tests/work.spec.ts#L3677) | Pass | — |
| 34 | [Lost Task deletion can resume and reconcile after its source is unavailable](../../application/apps/web/tests/work.spec.ts#L3712) | Pass | — |
| 35 | [Owner concern follow-up retains the original deadline zone through property changes and resume](../../application/apps/web/tests/work.spec.ts#L3901) | Pass | — |
| 36 | [Owner concern closure rechecks tasks at commit and blocks direct follow-up after closing](../../application/apps/web/tests/work.spec.ts#L3960) | Pass | — |
| 37 | [Conversation links an existing Task by name and opens the exact rental](../../application/apps/web/tests/work.spec.ts#L4225) | Pass | — |
