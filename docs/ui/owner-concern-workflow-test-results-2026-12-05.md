# Owner Concern workflow audit · December 5, 2026

Reviewed the packaged Operator app from commit `4cec8487` using Chromium and focused backend tests against disposable SQLite workspaces. The browser probes reproduced eight gaps. The property-filter gap was observed before a separate working-tree patch appeared. That patch was outside the package tested here. The review did not change application code, checked-in tests, or user data. [Prior delivery checkpoint](../active/owner-concern-workflow-remediation-checkpoint.md) · [Prioritized follow-up](../active/owner-concern-workflow-second-follow-up.md)

## Verification matrix

| Branch | Verification | Outcome |
| --- | --- | --- |
| Discover from Maintenance and Owners | Chromium directory and owner-prefilled action | Pass |
| Home and contextual detail links | Chromium rendered the Home review link, opened the full concern, and showed Back to Needs action and Add follow-up task. The property context continuation test passed. | Partial. The old Home scenario used a preview button before navigation. Its replay reached the detail. The final replay through task creation and return was blocked by tool approval. |
| General rental intake, summary and priority editing, saved confirmation | Chromium tests with updated locators in a temporary copy | Pass |
| Inbound conversation intake | Chromium replay preserved the source and narrative for a direct property link. A rental-only fixture qualified in the intake picker but had no shortcut on its detail. | Partial · Finding 4 |
| Vacancy intake | Chromium replay required a matching rental and recorded the observed vacancy without changing occupancy. | Pass |
| Lease and tenant intake | Filter tests exercised named lease and tenant choices. Source review checked the allowed lease states, context relationships, and participants. | Incomplete. The extra HTTP probe stopped at a lease-fixture HTTP 422 before it reached intake. Standalone browser submission for a lease, tenant, or ended-lease concern was not verified this turn. |
| Effective and historical owner eligibility | Chromium passed current relationship validation and rejection of a former owner for a server-timed concern. Backend tests covered reopening with archived historical sources. | Pass for exercised cases |
| Duplicate review | Chromium confirmed the ordinary duplicate dialog, reason, and separate record. A second probe changed the context after approval. | Fail · Finding 1 |
| Active, waiting, search, and closed queues | Chromium queue test passed. The temporary conditional filter replay covered owner/property order, suites, and lease visibility. A separate replay checked larger pages, a temporary 503, retry, and switch-owner behavior. | Partial · Finding 8 |
| Concern list continuation | API returned stable bounded pages in the backend contract tests. Another probe changed priority between requests. | Fail · Finding 7 |
| Official task creation and recovery | Chromium confirmed lost-response recovery returned one Task and the saved draft retained its original deadline zone. A direct form added a task after closure. | Fail for closed concerns · Finding 2 |
| Start, resolve, dismiss, and reopen | Backend lifecycle and archive safeguards passed. Chromium covered resolution after a pre-submit task change, terminal reopening, and a dismissed concern’s replacement. | Partial · Findings 3 and 6 |
| Correct a dismissed target | Chromium retained the predecessor and original committed result. Backend tests covered competing reopen and replacement. | Pass for exercised cases |
| File evidence | Chromium verified adding a file and opening its download. Backend coverage included preservation of original receipts on evidence changes. | Pass for exercised cases. UI access to older removals was reviewed from source only. |
| Existing conversations | Chromium verified link, unlink, and safe link retry after a lost response. A 21-conversation fixture exposed the management boundary. | Fail beyond the recent preview · Finding 5 |
| Persistence, recovery, and contracts | 129 focused backend tests passed, 67 unrelated endpoint cases deselected. This included encrypted backup and restore, receipt immutability, recovery validation, and bounded detail reads. The separate 32-test run also passed and overlaps this count. | Pass for exercised cases |

## Reproduced findings

### 1. Duplicate approval survives a change to the candidate context · High

1. Create active general-rental concerns on two properties owned by different owners.
2. Open `/maintenance?workflow=owner_concern.create&propertyId={first}`. Submit a matching concern and open **Keep as separate**. Check the confirmation and enter a reason.
3. Change the property and owner to the second context, then submit.

**Expected** · Review the second property's matching concern before creating a separate one.

**Actual** · The old candidate remained visible, the confirmation stayed checked, and the new concern saved on the second property. The initial `POST /api/owner-concerns` returned HTTP 409 `duplicate_review_required`. The second returned HTTP 200. A separate API probe confirmed that supplying the confirmation and reason without a bound review also succeeds. Chromium logged the expected 409 resource message. [Intake context](../../application/apps/web/src/workflows/concern-intake.tsx#L279) · [Create command](../../application/apps/server/app/modules/owner_management/application/service.py#L39)

### 2. A closed concern accepts a new official follow-up from a direct form · High

1. Resolve an open concern and confirm that Add follow-up task is absent on `/maintenance?record=concern&id={id}`.
2. Open `/maintenance?workflow=owner_concern.follow_up&target={id}` directly, enter a title, and save.

**Expected** · The form explains the closed state and the command rejects a new official follow-up.

**Actual** · `POST /api/owner-concerns/{id}/resolve` returned HTTP 200. The subsequent `POST /api/owner-concerns/{id}/follow-ups` also returned HTTP 200 and created a task while the concern remained resolved. [Action availability](../../application/apps/web/src/workflows/work-records.tsx#L544) · [Follow-up command](../../application/apps/server/app/modules/owner_management/application/service.py#L310)

### 3. A task can change after closure review and before the commit · High

1. Open the Resolve workflow for a concern with no active tasks.
2. Allow its last review read to complete. Pause only its resolve POST, create an active related Task, then forward the original POST.

**Expected** · Ask the operator to review the new task before closing.

**Actual** · `POST /api/tasks` returned HTTP 201. `POST /api/owner-concerns/{id}/resolve` returned HTTP 200. The concern was resolved and its active task count was one. The existing browser test confirms changes made before the final submit check are detected. The late change was applied between that check and commit. Dismiss shares the transition path and needs its own regression test. [Closure review](../../application/apps/web/src/workflows/work-command.tsx#L1270) · [Transition command](../../application/apps/server/app/modules/owner_management/application/service.py#L219)

### 4. Eligible rental-linked conversations lack a shortcut to intake · Medium

1. Record an inbound conversation from the owner with a rental link and no direct property link.
2. Find it with `GET /api/owner-concerns/origin-conversation-choices?propertyId={property}&ownerId={owner}&q={subject}`. Open `/conversations?record=communication&id={id}`.

**Expected** · Offer Record owner concern for the valid context, with a choice if more than one context applies.

**Actual** · The choices API returned HTTP 200 and included the conversation. Conversation detail returned HTTP 200 and offered no shortcut. Other indirect link types are supported in the resolver and need equivalent browser coverage. [Conversation shortcut](../../application/apps/web/src/workflows/work-records.tsx#L112) · [Context resolver](../../application/apps/server/app/bootstrap/owner_concern_context.py#L238)

### 5. Older ordinary conversation links cannot be managed from the UI · Medium

1. Link 21 existing, independent conversations to a concern through `PUT /api/owner-concerns/{id}/conversations/{conversation}`.
2. Open `/maintenance?record=concern&id={id}`. Follow the all-conversations link, locate the oldest association across pages, and open its conversation record.

**Expected** · An ordinary removable association can be unlinked regardless of age.

**Actual** · Links returned HTTP 204. Concern detail returned HTTP 200 and showed a count of 21 with only 20 recent records. The paginated `GET /api/communications?entityType=owner_concern&entityId={id}` found the oldest link. Its standalone detail offered no Unlink action. Older file-removal history has a similar preview limit in source and was not reproduced in Chromium. [Concern conversation actions](../../application/apps/web/src/workflows/work-records.tsx#L621) · [Recent evidence projection](../../application/apps/server/app/bootstrap/owner_concern_context.py#L695)

### 6. The UI and command disagree on returning an in-progress concern to Open · Medium

1. Start an open concern. Reopen its record from the directory and inspect the actions.
2. Submit the confirmed transition directly through `POST /api/owner-concerns/{id}/reopen`.

**Expected** · The available operator actions and accepted transitions agree.

**Actual** · The In progress detail offered Edit, Resolve, and Dismiss. The reopen endpoint returned HTTP 200 and changed the state to Open. Confirm whether this is an intended triage action before changing behavior. [Concern actions](../../application/apps/web/src/workflows/work-records.tsx#L530) · [Transition rules](../../application/apps/server/app/modules/owner_management/application/service.py#L242)

### 7. Paging repeats a concern after its priority changes · Medium

1. Read `GET /api/owner-concerns?pageSize=1` in a fixture with an urgent concern and a normal one. Keep the continuation.
2. Change the first concern's priority from urgent to low using `PATCH /api/owner-concerns/{id}`.
3. Follow the original continuation and then the new continuation.

**Expected** · Continue through a consistent result or request a restart with the same filters.

**Actual** · The reads and patch returned HTTP 200. The normal concern appeared next and the original concern appeared again on page three. An omission under the inverse order change is a risk inferred from the cursor logic. [Cursor validation](../../application/apps/server/app/modules/owner_management/application/service.py#L475) · [Queue ordering](../../application/apps/server/app/modules/owner_management/infrastructure/unit_of_work.py#L133)

### 8. Reloading and changing the owner can clear a selected property · Medium

1. In `/maintenance?tab=concerns`, select an owner and property, set the type to Lease, and select a lease period. Reload with the selected filters. The replay also exercised a lease-period 503 and retry.
2. Pick a different owner while leaving the property untouched.

**Expected** · Keep the selected property and clear incompatible lease and tenant choices.

**Actual** · The browser showed **All properties** and disabled Lease period with **Select a property to see lease periods**. The same result occurred in two replays before the separate working-tree patch. A fresh packaged replay is needed to verify that patch. [Filter submission](../../application/apps/web/src/workflows/concern-filters.tsx#L251) · [Property dropdown](../../application/apps/web/src/workflows/maintenance-context.tsx#L176)

## Browser suite maintenance and cleanup

- Of 17 checked-in scenarios, eight passed. Nine timed out or asserted outdated property-picker markup before reaching the intended behavior. They covered standalone saved confirmation, conditional filter layout, paged filters, inbound intake, create/edit, duplicates, vacancy, dismissed correction, and deadline-zone resume.
- With locator updates in temporary copies, eight of those nine eventually passed. The paged-filter test reproduced Finding 8. These are replay results, not a passing run of the checked-in suite. The additional property-context test passed. The Home replay confirmed direct navigation and exposed more stale locator assumptions. Automatic approval review rejected a further Home run because workspace credits were exhausted, so the end-to-end return remains unverified.
- No uncaught Chromium errors were observed in the targeted defect probes. The duplicate challenge produced an expected HTTP 409 resource message. The filter replay intentionally injected one HTTP 503. The separate lease fixture received HTTP 422 during setup before a concern submission.
- The disposable server was stopped. No synthetic audit record was created in an operator workspace. The tests did not use hosted services, email, or a container. Working-tree changes that appeared independently during the review were left in place.
