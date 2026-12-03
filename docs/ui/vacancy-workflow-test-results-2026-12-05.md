# Vacancy workflow audit · December 5, 2026

Reviewed the current checkout at `a51bc762` with focused backend tests, packaged-app Playwright tests, and Chromium probes against a disposable SQLite workspace. The audit follows vacancy from initial classification through scheduling, correction, Home and Properties discovery, and lease handoffs. Application code and checked-in tests were left untouched. [Prioritized follow-up and acceptance criteria](../active/vacancy-workflow-follow-up.md) · [Implementation checkpoint](../active/vacancy-workflow-checkpoint.md)

## Validation results

| Branch | Result | Evidence |
| --- | --- | --- |
| Initial Occupied, Vacant, and Unknown | Gap | Guided classification works. The Units shortcut rejects an initial same-day vacancy. See finding 1. |
| Independent leasing status | Gap | A rental can be vacant and unavailable or occupied and available. The initial form/API accepts a past available-later date that the change endpoint rejects. See finding 3. |
| Property-local dates and effective rollover | Pass in backend | The status projection derives the day from the property's zone. A recorded future leasing date becomes effective on that local day. A live midnight rollover was outside this audit. |
| Scheduled vacancy, reschedule, cancel | Gap | Latest manual schedule can be rescheduled or cancelled without altering current occupancy early. Some other offered actions reject. See finding 2. |
| Current correction, stale revision, interrupted response | Pass with test selector drift | A correction keeps the recorded date. A stale availability write retains edits and a lost response reconciles. See browser results below. |
| Archived rental and foreign IDs | Pass | Archived rental writes were rejected, and the vacancy remained recorded. Revision and foreign-child checks passed in focused tests. |
| Home vacancy, unknown, unavailable, and pagination | Gap | Separate counts, bounded pages, and frozen capture passed. The vacant list opens the property without targeting the matching rental. See finding 4. |
| Properties combined filters | Gap | Single-home combination passed. A mixed-suite property can match a combination that none of its individual suites satisfies. See finding 6. |
| Lease start, move-out, termination, and renewal | Gap | Tests covered historical lease entry and correction, ordinary ending, termination, corrected or removed early vacancy, and continuous renewal. A vacant rental with a still-executed predecessor offers a draft without explaining the signing blocker. See finding 5. |
| Information review acknowledgment | Pass observed in Chromium | The current direct link opens the rental source. Saving an acknowledgment preserves missing occupancy and availability. The checked-in test expects the former disclosure button. |
| Owner concern about vacancy | Pass | The concern uses the matching rental and retains the observed facts. Recording it does not change occupancy. |
| Atomic writes and unavailable reads | Pass in focused tests | Backend tests covered rollback and lifecycle guards. Browser coverage distinguishes unavailable inventory from a successful zero. |

**Backend.** 87 passed, 160 deselected across Portfolio, Home inventory, and Leases.

**Playwright.** The checked-in runs passed 24 of 27. The three failures came from assertions for the former “Review current source” action, the former rental name field label, and a disclosure replaced by a direct Information review link. All three passed in temporary copies with the current selectors. An optional archive scenario passed in both themes after updating its expected Back link from Setup to Units and its confirmation label. An optional keyboard scenario remained incomplete because Units no longer displays “Review status for Whole home” for the fixture's missing-classification state. The checkout retains these tests. [Portfolio status specs](../../application/apps/web/tests/portfolio-status.spec.ts) · [Workflow specs](../../application/apps/web/tests/workflows.spec.ts) · [Home drill-down specs](../../application/apps/web/tests/home-drilldowns.spec.ts)

**Chromium probes.** No uncaught page errors were observed. HTTP errors below came from the deliberate workflow submissions. Fixture writes were limited to the disposable workspace. The probe server was stopped after verification. Full-suite, production, and backup/restore qualification were outside the audit.

## Confirmed findings

### 1. A new rental's Set occupancy action rejects today's vacancy

1. Create a home and leave occupancy unclassified.
2. Open `/properties/{property}/units`, choose **Set occupancy**, choose **Vacant**, and enter the property-local date shown for today.
3. Save.

**Expected.** Save the initial classification from the action that the rental offers.

**Actual.** The action opens `/properties?workflow=portfolio.occupancy.change&target={rental}`. `PUT /api/spaces/{rental}/occupancy` returns HTTP 400 with “A transition already exists for this effective date.” Occupancy stays Unknown. The initial classification route can record it. A same-day change to a rental that is already classified correctly remains subject to the same-day rule. [Unit action](../../application/apps/web/src/workflows/portfolio.tsx#L300) · [Occupancy guard](../../application/apps/server/app/modules/portfolio/application/service.py#L1430)

### 2. Scheduled transitions expose actions they cannot complete

1. Classify a rental as Occupied and schedule a future Vacancy.
2. In `/properties/{property}/units`, open **Scheduled occupancy** and choose **Correct occupancy** for the future entry. Change the status, add a reason, and save.
3. Add a later scheduled transition and try cancelling the earlier entry.

**Expected.** Each displayed action can work for its row, or the row tells the operator what to resolve first.

**Actual.** `POST /api/spaces/{rental}/occupancy/{period}/correct` returns HTTP 409, “Only a current manual occupancy transition can be corrected.” Both rows show Cancel, Replace, Reschedule, and Correct. `POST /api/spaces/{rental}/occupancy/scheduled/{period}/cancel` returns HTTP 400 for the earlier row, “Only the latest scheduled occupancy transition can be cancelled.” The server also limits replacement and rescheduling to the latest transition. The replacement form's date instruction adds confusion because changing the date uses rescheduling. [Scheduled controls](../../application/apps/web/src/workflows/portfolio.tsx#L414) · [Form copy](../../application/apps/web/src/workflows/command.tsx#L200) · [Lifecycle guards](../../application/apps/server/app/modules/portfolio/application/service.py#L1513)

### 3. Initial classification and leasing-status changes disagree on past dates

1. Use a new rental and assign Vacant and Available later, with yesterday as the leasing date.
2. Compare the initial classification submission with that same date in Change leasing status.

**Expected.** The same date rule applies to new leasing intentions in both forms.

**Actual.** `PUT /api/spaces/{rental}/classification` returns HTTP 200, saving `available_on` with an effective status of `available_now`. `PUT /api/spaces/{rental}/availability` returns HTTP 400, “A leasing date cannot be in the past.” Effective rollover of previously saved dates remains valid. [Write paths](../../application/apps/server/app/modules/portfolio/application/service.py#L1907) · [Effective status](../../application/apps/server/app/modules/portfolio/application/status_read_model.py#L60)

### 4. Home vacancy links lose the selected suite and omit leasing status

1. In a multi-suite property, set the second suite to Vacant and Not available.
2. Open `/home/inventory?occupancy=vacant&propertyId={property}`.
3. Click **Review occupancy and availability** from the second suite's card.

**Expected.** The card communicates current leasing readiness, opens the selected suite in view, and offers a contextual return.

**Actual.** The inventory read and Units navigation loaded successfully. The vacancy card omitted the suite's leasing status. Its link was `/properties/{property}/units` without a rental target. At 390 × 844 the selected heading remained below the viewport, about 1,618 px from its top. Other leasing links use the existing rental anchor. [Home inventory card](../../application/apps/web/src/shared/home-inventory-page.tsx#L52) · [Rental card](../../application/apps/web/src/workflows/portfolio.tsx#L182)

### 5. An early move-out leaves a handoff gap before the next lease can be signed

1. Record an early move-out on an executed lease and leave the original lease open.
2. From `/properties/{property}/leases`, start the next draft and try to sign it.
3. End the prior lease, then revisit Units before signing the successor.

**Expected.** The UI explains the signing prerequisite and identifies the lease that recorded the vacancy, including its actual lifecycle status.

**Actual.** The early move-out records vacancy while leaving the lease executed, as intended. Drafting is offered. Signing the successor through `POST /api/leases/{successor}/execute` returns HTTP 409, “Another source owns the space occupancy timeline.” After `POST /api/leases/{prior}/end` succeeds with HTTP 200, Units labels that ended source “From active lease.” The same successor can then sign with HTTP 200. [Property lease actions](../../application/apps/web/src/shared/context-reads.tsx#L1099) · [Occupancy source label](../../application/apps/web/src/workflows/portfolio.tsx#L321) · [Lease timeline boundary](../../application/apps/server/app/modules/leases/application/service.py#L2713)

### 6. Combined property filters can match across suites

1. Configure Suite East as Vacant and Not available and Suite West as Occupied and Available now.
2. Open `/properties?propertyId={property}&occupancy=vacant&availability=available_now`.

**Expected.** Someone looking for a vacant, available suite can identify whether an individual suite meets both conditions.

**Actual.** The directory read succeeded and showed one matching property. Separate property-level predicates match one suite per condition. This is consistent with the documented property-level filter and leaves the rental-level question unanswered. [Directory predicates](../../application/apps/server/app/modules/portfolio/infrastructure/directory_reader.py#L75) · [Property filter contract](../modules/portfolio.md#read-and-api-contracts)

## Further improvements from source review

- Expose the rental's occupancy history, including dates, reasons, source, and retained changes. The correction fallback already tells the operator to choose a period from rental occupancy history, but the current Units view provides no such destination. [Correction fallback](../../application/apps/web/src/workflows/portfolio.tsx#L567)
- Add a discoverable view of upcoming vacancies and refresh the Properties view on an effective transition. The Home tests verify current occupancy and bounded as-of paging. The shared property-record query has no property-transition timer. [Property query](../../application/apps/web/src/shared/use-property-record.ts)
- Explain the one-transition-per-day rule beside the date field and link to the current correction when its recorded facts are wrong. The correction already preserves the date. Two real transitions in one day would require a separate policy decision.
- Give each vacant rental an actionable next step based on recorded leasing status, lease ownership, and optional preparation work. Keep future vacancy separate from current vacancy counts. Align review wording and home/suite terminology and turn the failing entry paths into submit-through regressions.
- Use one contextual Back link on occupancy Information review and format the property-local date like Home. After opening the vacancy review from Home, two links with different labels pointed to the same collection, and the review details printed the date as raw ISO. The checklist still showed missing occupancy and availability after the acknowledgment was saved. [Review date](../../application/apps/web/src/shared/coverage.tsx#L849)
