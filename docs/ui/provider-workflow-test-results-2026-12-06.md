# Provider workflow audit and verification

December 6, 2026 · Checkout `8a774773` · [Prioritized follow-up](../active/provider-workflow-audit-follow-up.md)

Scope covers the Provider directory, new and designated identities, profile and IDs, contacts, category catalog and assignments, services, service areas, other work, references, reputation, archive and restore, and Maintenance quote/assignment/work history and Finance handoffs. Playwright and Chromium probes used the packaged frontend and disposable local workspaces with synthetic records. The existing working-tree edit to Late fees was left intact. No hosted or personal workspace was used.

This report records the pre-change baseline. See the [delivery checkpoint](../active/provider-workflow-checkpoint.md) for implementation verification.

## Confirmed findings

### 1. Add provider can duplicate a shared identity

1. Create a shared individual with `POST /api/parties`. Open `/providers?workflow=provider.create`.
2. Enter the same name and kind and provide the fields needed by the current form.
3. Save and compare the Party identity returned by `POST /api/providers`.

Expected: allow reuse of the existing Party or explicitly review the same-name candidate before creating another. Actual: 201, Provider saved, and another Party ID without a warning. The duplicate lookup checks Provider profiles only. Designating the existing identity is supported from its separate Party page. [Provider create lookup](../../application/apps/web/src/workflows/providers.tsx#L257) · [Party role action](../../application/apps/web/src/workflows/identity-detail.tsx#L446)

### 2. The form requires an ID before the Provider reaches the intended readiness gate

1. Open `/providers?workflow=provider.create` and fill the name.
2. Try to remove the initial blank ID row, then submit.

Expected: save the profile and defer assignment readiness until an ID is recorded. Actual: the last row cannot be removed. Submission fails before a Provider API request with “official ids 1 · document type” and “official ids 1 · last four.” A second probe confirmed that the profile editor also disables removing the last ID. On the detail page a synthetic full number was masked initially and appeared only after **Show ID number**. Direct API creation with no IDs returned 201; Provider details correctly identify the missing ID. [Create and profile ID fields](../../application/apps/web/src/workflows/provider-fields.tsx#L175) · [Existing policy](../modules/providers.md#official-identification)

### 3. Known-ineligible providers can still be submitted for assignment

1. In `/maintenance?workflow=maintenance.assignment.create&target=<issue>`, select an active Provider with no IDs and enter a direct-assignment reason.
2. Observe the missing-ID message and click **Assign provider**.

Expected: an actionable ID setup handoff and disabled assign until the known problem is resolved, with the draft still savable. Actual: the button is enabled. `POST /api/maintenance-issues/<issue>/assignments` returns 409 and explains the ID requirement. The link opens general details. **New provider** opens a generic Provider form with a back link to Assign provider. Selecting the created Provider and returning to the specific draft are not encoded in that handoff. [Assignment readiness and links](../../application/apps/web/src/workflows/quote-context.tsx#L13)

### 4. Category actions offer choices the server correctly rejects

1. Assign a catalog category and open **Add category** again. Select the same category.
2. Separately archive an assignment and its catalog category, open the Provider with `?history=true`, then use **Restore** and confirm.

Expected: prevent a duplicate choice and explain that restoring the assignment first needs an active category. Actual: the duplicate dispatches to `POST /api/providers/<provider>/category-assignments` and gets 409. The second attempt offers Restore but its recovery PUT returns 409 and shows “The source is unavailable, changed, or has an official draft.” The assignment restored successfully when its catalog entry was active, with command 200 and one committed receipt. [Category options and actions](../../application/apps/web/src/workflows/providers.tsx#L97)

### 5. Read failures block unrelated edits or masquerade as absent choices

1. Return a synthetic 503 from `GET /api/provider-categories`; open `/providers?workflow=provider.profile.patch&target=<provider>`.
2. Return a 503 from `GET /api/properties`; open the Provider’s Add work history form.
3. Return a 503 from `GET /api/providers`; open a specific issue’s Record quote form.

Expected: unrelated edits remain usable. Required lookups show a specific error and Retry; optional lookup failures remain visible while typed input is preserved. Actual: profile editor shows the catalog error and no form; work history shows an empty Property id picker and no error; the quote form displays a command-context error without Retry. The shared Provider preamble also returns on these read errors before mounting the recoverable command. Reconciliation under that condition needs a regression test. [Provider preamble](../../application/apps/web/src/workflows/providers.tsx#L33) · [Maintenance source prefetch](../../application/apps/web/src/workflows/work-command.tsx#L178)

### 6. Archive confirmation omits current engagements

1. Assign a ready Provider to an open issue. Open `/providers?workflow=provider.archive&target=<provider>`.
2. Read the confirmation, archive it, then read `GET /api/maintenance-issues/<issue>`.

Expected: the operator sees that a current assignment will remain in place, with a link to the issue. Actual: the text mentions work history, quotes and expenses but gives no indication of the current engagement. Archive returned 200 and the Maintenance assignment remained current (`endedAt: null`). Keeping the assignment intact is the intended boundary. [Archive notice](../../application/apps/web/src/workflows/providers.tsx#L226)

### 7. Retained history lacks an accessible entry point

1. Open Settings → Provider categories and inspect an edited category card. On Provider Details, inspect the profile, work/reference sections and an edited reputation link.
2. Look for History before and after **Show archived records**.

Expected: lazy access to retained changes including earlier names and notes or archive/restore changes. Actual: category/profile/child presentation has current facts and archived-record visibility but no History control. Existing category history browser coverage stops at the missing control. The browser's 30-second timeout here is a product gap, unlike retired label mismatches. [Category actions](../../application/apps/web/src/workflows/providers.tsx#L625) · [Child cards](../../application/apps/web/src/workflows/providers.tsx#L735) · [Existing History component](../../application/apps/web/src/workflows/reads.tsx#L104)

### 8. Navigation restores the filter URL but loses the user's focus

1. On `/providers?q=Probe%20Mechanical` at narrow width, focus a card and press Enter.
2. Follow **Back to Providers**, then inspect focus. Separately toggle **Show archived records** in Provider Details and press browser Back.

Expected: the same filter and card focus return, and filter tweaks do not add a workflow navigation step. Actual: the search URL and card return, but focus lands on the containing section. Toggling history pushes a URL entry and browser Back only untoggles the filter. [Directory card link](../../application/apps/web/src/workflows/providers.tsx#L1056) · [History toggle](../../application/apps/web/src/workflows/providers.tsx#L395)

### 9. Read-only empty directory still asks the operator to create a Provider

1. Serve a normal bootstrap with simulated `canWrite: false` and a successful empty Provider directory response.
2. Open `/providers`.

Expected: a read-only empty state. Actual: **Add a provider** links to the create form while two notices report that workspace writes are unavailable. Backend write protection remains authoritative. [Empty-directory CTA](../../application/apps/web/src/workflows/providers.tsx#L1035)

### 10. A property-scoped Provider directory omits Maintenance work

1. Assign a Provider to an issue and record a partial completion through `POST /api/maintenance-issues/<issue>/work-journal`.
2. Open Provider Details. Confirm that **Maintenance jobs** shows the entry and **Other work** is empty.
3. Read `GET /api/providers?propertyId=<property>` for the same property.

Expected: the filter includes qualifying Maintenance work, or its help specifies that it only covers manually recorded other work. Actual: the read succeeds and excludes that Provider despite the journal entry. The issue remains open and the assignment remains active, as intended. The visible scope hint says “recorded work” without qualifying it. [Property filter](../../application/apps/server/app/modules/vendors/infrastructure/unit_of_work.py#L194) · [Directory scope hint](../../application/apps/web/src/workflows/providers.tsx#L996)

## Additional improvements from source inspection

- The **Maintenance jobs** section reads journal entries and does not represent all active assignments. Property choices and display-name hydration use a broad paged list with a fixed cap. A missing name silently hides the work card’s property link. [Work journal](../../application/apps/web/src/workflows/work-journal.tsx#L78) · [Provider property read](../../application/apps/web/src/workflows/providers.tsx#L33)
- Directory counts show the current page as a count without scope, pagination has only Next and Back to first page, and advanced filters have no active count. A stale/archived category can continue to filter the URL while missing from the select. Maintenance provider choices preload up to 20 pages without a name search. [Provider directory](../../application/apps/web/src/workflows/providers.tsx#L851) · [Maintenance provider picker](../../application/apps/web/src/workflows/work-command.tsx#L178)
- Provider Details starts Tasks and Conversations through the shared Party, but has no named link back to related records. Reference phone/email values use generic facts, unlike the actionable shared contact links. [Provider actions](../../application/apps/web/src/workflows/providers.tsx#L317) · [Contact and reference presentation](../../application/apps/web/src/workflows/providers.tsx#L471)
- Provider work-history forms say “Property id,” and category assignment says “Category id.” Align these with the actual named selections and align the **Add provider** manual and form vocabulary. [Provider fields](../../application/apps/web/src/workflows/providers.tsx#L232) · [Manual](../../manual/portfolio-and-people.md#providers-and-categories)

## Verification matrix

| Branch | Result |
| --- | --- |
| New and shared identities, official IDs | Browser confirmed new create, duplicate gap, ID-gated UI, masked/reveal detail, and shared Party designation followed by archive and restore without changing the Party ID. Existing browser ID test currently stops at old country wording. Backend tests exercise designate, IDs, lifecycle, replay, validation and redaction. |
| Categories and assignments | Browser confirmed duplicate rejection, active assignment restore and retired catalog recovery guard; category lost-response recovery and unavailable catalog retry passed. Full UI edit coverage is affected by retired form controls and missing History. |
| Profile, contacts and children | Source read and browser independence probes completed. Backend coverage includes child revisions, replay, transactional writes and backup/restore. See browser suite details below for client cases blocked by stale selectors. |
| Maintenance and Money | Browser passed quote creation, assignment, ending, withdrawal and replacement without creating paid expenses. A separate paid-expense test passed with a named Provider and one spending record. The journal probe confirmed source-owned entries appear on Provider Details without changing issue or assignment state. Avoid/reassign browser test currently stops on the old link. Backend verifies reassignment and journal rules. |
| Readiness, directory and accessibility | Browser confirmed unavailable versus empty, restored filter URL, lost focus, pushed history and forbidden empty-state CTA under simulated read-only. Desktop and theme checks are covered only where the existing browser tests reach those assertions. |
| Test isolation | No uncaught page errors in the custom probes. Injected 503s were synthetic. Workspace and browser sessions were disposable. No external reputation URL was opened. |

## Automated runs

- Main Playwright selection across Provider categories, IDs, workflows and Maintenance passed 9 of 20 tests. Passed cases cover empty/unavailable directory handling, local date display, service and category recovery, service area/reference search, reputation lost-response and invalid/duplicate link protection, independently saved Provider children, and the working quoted assignment path.
- The 11 Playwright failures included a missing category History control and outdated expectations for the retired description clear control, ID country field, Provider create and preference labels, confirmation labels, reassignment link, and external reputation link. One mixed test stopped on an Appointment Reschedule role mismatch before reaching the Provider assertions. The first failed assertion is the limit of each browser result; later steps in those tests remain unproved by that run.
- The separate Maintenance and Money handoff run passed the named Provider paid-expense case and stopped in two work-journal tests at the former UTC input and legacy confirmation labels. A separate browser read of a real journal entry verified the Provider history projection after a successful journal API write. The complete journal editing and correction UI paths remain unproved by this run.
- The Provider and Maintenance focused backend selection passed 159 tests and failed two. The Provider-owned rerun passed 148 with one overlapping failure. The route metadata test assumes all `router.routes` entries have `operation_id`, but FastAPI also returns an included-router wrapper. The Maintenance HTTP test expects 200 when withdrawing a currently assigned quote; the API returns 409, consistent with the dedicated backend guard and passing browser coverage. [Router contract assertion](../../application/apps/server/app/modules/vendors/tests/test_slice20_router_boundaries.py#L40) · [Maintenance contract assertion](../../application/apps/server/app/modules/maintenance/tests/test_workflow.py#L2070)
