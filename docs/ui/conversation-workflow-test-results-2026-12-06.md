# Conversation workflow verification · December 6, 2026

Audited checkout `c57199ca` with a freshly packaged local web app, Chromium, and a disposable synthetic workspace. The focused suites used isolated Playwright and pytest workspaces. The independent browser checks used `http://127.0.0.1:18747`. UUID placeholders below refer to synthetic fixtures. No live workspace, hosted service, or external message delivery was used.

## Verification matrix

| Branch | Verification | Result |
| --- | --- | --- |
| Standalone and property-linked logging | Chromium immediate and draft saves, including an Eastern property in a Pacific browser | HTTP 200. Server stamp matched creation time and used the Eastern property zone. The form still offered editable time controls (C3). |
| Maintenance, owner concern, and retained-source entry | Chromium context reads and concern workflows, focused tests and form review | Property details passed. Concern creation, linking, unlinking and lost follow-up passed. The maintenance-context and Intake browser suites stopped at the assertions listed below. Standalone/Property live saves do not qualify every entry point. |
| Rental, lease, party, rent, renewal, and Task context | Typed API and browser routing review | API supports these types. Existing linked rental/renewal rows lack direct navigation (C8). Each typed entry point still needs a browser round trip. |
| Draft edit and record | Chromium draft edit, HTTP record and readback | Record returned 200, retained the time, and attached one requested Task. Draft channel edit returned 200 without applying the selected value (C2). |
| Draft abandonment and optional follow-up | Chromium create-as-draft and draft details | Saving a draft with follow-up returned 200 and created an open Task. There is no discard control for a saved Conversation draft (C4, C11). |
| Current, replaced, and corrected records | HTTP correction and live detail/directory reads | Original became superseded, replacement became recorded, original Task and timestamp survived. The replacement gave no direct indication of the still-open Task (C6). |
| Participant/contact and linked-source validation | Backend suite and browser name lookup | Existing participant selected by name. Backend covered archived participants on publication, duplicate/typed validation and zone refresh. Create-person cancellation and full contact/picker permutations were reviewed in code. |
| Directory and contextual returns | Chromium card-to-detail return, scope controls, and missing source | Filtered return URL survived. Competing scope returned 422 and missing property metadata returned 404 (C1, C7). Default timeline included both versions and body text (C6, C9). |
| Dates, cursor, and follow-up filtering | Backend suite plus browser control inventory | Server-side local-calendar filters, bounded cursors, selective ranges, Task status filtering and set-based reads passed. Participant and follow-up filters lack visible controls (C10). |
| Read-only and unavailable UI | Chromium with bootstrap response set to read-only, source inspection | Two write links remained visible. Missing-scope failure left a loading label. No mutation was attempted under read-only (C5, C7). |
| Lost response, stale revision, idempotency, and rollback | Backend suite plus isolated browser response-loss probe | Backend tests covered replay after later mutations, stale writes, rejected key reuse, rollback and audit durability. Browser results below. |
| Persistence, restore, and audit privacy | Focused backend suite | Schema constraints, audit redaction, query budgets, and encrypted backup/restore passed. No production backup or restore was performed. |

## Confirmed findings

### C1 · A visible filter breaks the contextual directory

1. Open `/conversations?entityType=property&entityId=<property>`.
2. Select that property in the visible **Property** dropdown.

**Expected.** Continue within the selected context, or explicitly switch scope.  
**Actual.** `GET /api/communications` sent both scope forms, returned HTTP 422, and replaced the list with “Records unavailable: Use one context-link filter.” Chromium logged the 422. Clear filters can recover. This can also affect other typed contexts when the Property filter is present. [Directory query and filter](../../application/apps/web/src/workflows/work.tsx#L293), [scope validation](../../application/apps/server/app/modules/communications/api/router.py#L312).

### C2 · Edit draft accepts a channel change that never saves

1. Save a Phone conversation as a draft and open `/conversations?workflow=communication.patch&target=<draft>`.
2. Change **Channel** to Email and save. Reopen the record.

**Expected.** A visible editable field persists, or the form clearly shows that the value is fixed.  
**Actual.** `PATCH /api/communications/<draft>` returned HTTP 200. The stored channel remained Phone and the form presented no error. Direction uses the same editable UI even though the PATCH contract omits both fields. [Controls](../../application/apps/web/src/workflows/communication-fields.tsx#L542), [PATCH contract](../../application/apps/server/app/modules/communications/api/router.py#L78).

### C3 · Conversation time controls have reappeared

1. Open `/conversations?workflow=communication.create&entityType=property&entityId=<Eastern property>` in a Pacific browser.
2. Inspect **Conversation details** and record a synthetic conversation.

**Expected.** The server provides the recording time and property zone. The form has no event-time or zone input.  
**Actual.** **Occurred at** appeared as a required picker and the zone disclosure reflected the browser zone. The HTTP 200 save used the correct server stamp and property zone. The editor and correction reuse these controls. A Task due-time picker remains useful when a follow-up is requested. [Time fields](../../application/apps/web/src/workflows/communication-fields.tsx#L604), [documented contract](workflows.md).

### C4 · Save as draft can create a live Task

1. From `/conversations?workflow=communication.create`, enter notes and select a participant.
2. Select **Save as draft**, then **Create a follow-up task**, enter a title, and submit.

**Expected.** Saving draft notes clearly defers Task creation until recording.  
**Actual.** `POST /api/communications` returned 200 with a draft and a linked open Task. The draft detail also exposes **Add follow-up task**, which opens `/tasks?workflow=task.create&relatedEntityType=communication&relatedEntityId=<draft>`. The audit opened that standalone form without submitting it. [Form](../../application/apps/web/src/workflows/communication-fields.tsx#L632), [create transaction](../../application/apps/server/app/modules/communications/application/service.py#L235), [detail action](../../application/apps/web/src/workflows/work-records.tsx#L325).

### C5 · Read-only pages offer write actions

1. Load a recorded conversation and a property-scoped directory with `canWrite: false` in the intercepted bootstrap response.
2. Inspect the detail actions and directory header.

**Expected.** Browsing remains available and write CTAs are hidden.  
**Actual.** **Add follow-up task** and the scoped **Record conversation** link remained visible. This is an affordance defect. The probe did not submit a mutation or evaluate hosted enforcement. [Scoped header](../../application/apps/web/src/workflows/work.tsx#L130), [detail action](../../application/apps/web/src/workflows/work-records.tsx#L325).

### C6 · Corrected records hide the original's work and crowd the current timeline

1. Record a conversation with a Task, correct it, and open the replacement at `/conversations?record=communication&id=<replacement>`.
2. Visit the same channel in the default directory.

**Expected.** Distinguish current entries from history and surface still-relevant Tasks on the replacement while preserving their original ownership.  
**Actual.** `POST /api/communications/<id>/correct` returned 200. The superseded original retained one Task and the replacement listed zero. Its generic **Conversation history** link was the only route back to the original's Task. Both entries appeared in the default directory. [Detail](../../application/apps/web/src/workflows/work-records.tsx#L349), [correction transaction](../../application/apps/server/app/modules/communications/application/service.py#L492).

### C7 · Missing source stays “Loading record…”

1. Open `/conversations?entityType=property&entityId=<missing property>`.
2. Wait for the property request to finish.

**Expected.** Explain the unavailable context and offer an exit or retry.  
**Actual.** `GET /api/properties/<id>` returned 404 with the matching Chromium console error. The scope banner still read “Loading record…” after the request ended. Record detail also reports a failed Conversation read without the in-place retry provided for concerns (source review). [Scope banner](../../application/apps/web/src/workflows/work.tsx#L392), [detail load states](../../application/apps/web/src/workflows/work-records.tsx#L188).

### C13 · Saved confirmation shows raw values and repeats the recording time

1. Record a conversation with a Task from `/conversations?workflow=communication.create`.
2. If the response is interrupted, choose **Check original result** and inspect the recovered confirmation.

**Expected.** Confirm the saved conversation and Task, with one readable recording time and clear links to both.  
**Actual.** The recovered screen showed raw values such as `inbound`, `recorded`, and `applied`. **Recorded**, **Recorded at** and **Created at** repeated the same instant. Even though the Task was listed, the available CTA was **Add follow-up task**. [Saved presentation](../../application/apps/web/src/workflows/saved-command.tsx).

## Further improvements from source review

| ID | Improvement and evidence |
| --- | --- |
| C8 | Complete named context navigation. Saved rental and renewal links fall through to non-clickable generic text; the picker omits supported rent, renewal and Task types. Give rentals the exact unit destination, renewals their lease section, and retained sources their named record. Verify return to the Conversation. [Metadata resolver](../../application/apps/web/src/workflows/task-related-record.tsx#L210), [picker](../../application/apps/web/src/workflows/communication-fields.tsx#L35), [Related records](../../application/apps/web/src/workflows/work-records.tsx#L1729). |
| C9 | Keep message bodies in by-choice detail views. Chromium displayed the synthetic body on both directory cards, and the list API returns the entire body and participant contact payload. Use compact metadata cards and a minimal list projection. Keep content available in the detail. [Directory card](../../application/apps/web/src/workflows/work.tsx#L841), [list response](../../application/apps/server/app/modules/communications/api/router.py#L145), [module boundary](../modules/communications.md). |
| C10 | Add named participant and linked follow-up filters. Their values are hidden inputs today, and a URL containing only linked Task status does not activate **Clear filters**. Provide visible filter state, consistent date labels, and separate scope clearing. [Filter state](../../application/apps/web/src/workflows/work.tsx#L373), [hidden fields](../../application/apps/web/src/workflows/work.tsx#L550). |
| C11 | Make abandonment explicit. Conversation draft actions are Edit draft and Record conversation, while recovery’s Discard applies to unfinished form input. Add a deliberate way to discard an unused saved Conversation draft after checking its dependents. Make it clear that **Create & add** commits a contact profile immediately, even if the Conversation form is abandoned. [Draft actions](../../application/apps/web/src/workflows/work-records.tsx#L279), [inline profile creation](../../application/apps/web/src/workflows/communication-fields.tsx#L432). |
| C12 | Clarify confirmations and evidence handoffs. Use distinct **Record conversation** and **Save as draft** outcomes, instructions for continuing a draft, and explicit source labels. The manual still instructs users to choose a time zone and implies every save goes through a draft. Intake retention, source linking and Conversation recording should stay separate. [Save mode](../../application/apps/web/src/workflows/communication-fields.tsx#L627), [manual](../../manual/tasks-and-evidence.md#record-a-conversation). |

## Test results and cleanup

- **Backend** — 43 passed, 678 deselected. Ran focused Communications and Operator tests selected by `communication or conversation`.
- **Playwright** — 5 passed and 6 failed. The five passes covered property Conversation timestamps, originating a concern, a lost concern follow-up, linking a saved conversation to a concern, and unlinking a conversation beyond the first preview.

| Failed check | First observed failure |
| --- | --- |
| Intake manual admission and lost response | Expected **Retained sources** heading after the action. The test did not prove the final return step. |
| Intake retention and explicit links | Expected lowercase `superseded` text. Review the current status assertion and finish checking correction lineage. |
| Conversation directory responsive cards | Old selector expects `.work-directory-card`. The mock response also omits `followUpTasks`, causing a browser exception before layout assertions. |
| Party-owner Reporter correction | Timed out looking for an old Reporter combobox label. The remainder of the linked workflow did not run. |
| Conversation draft, follow-up and correction | Timed out at **Body (required)**, now **Message / notes (required)**. Independent probes exercised the draft and correction state changes. |
| Lost manual recording response | Timed out at the same old body-field locator. Independent probe below. |

The independent lost-response probe observed HTTP 200 at the server before aborting the response in Chromium. **Check original result** displayed **Conversation saved**. Readback found one Conversation and one Task, and only one create request was sent. The aborted response logged the expected `net::ERR_FAILED`. No other page errors were observed beyond the HTTP failures documented in the findings.

The disposable loopback server was stopped after these checks. Hosted behavior and external delivery were outside this audit. See the [prioritized follow-up](../active/conversation-workflow-follow-up.md).
