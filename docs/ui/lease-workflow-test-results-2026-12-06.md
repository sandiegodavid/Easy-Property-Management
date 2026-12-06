# Lease workflow review and verification

December 6, 2026 · Source revision `b89f5610`. The review covered Lease-owned commands, their operator entry points, and the first handoff into Portfolio, Home, Finance, inspections, and evidence. The [prior workflow review](leasing-workflow-review.md), [renewal checkpoint](../active/renewal-workflow-follow-up.md), [ending checkpoint](../active/lease-ending-workflow-follow-up.md), and [lease terms extension](../active/LEASE_TERMS_EXTENSION_DESIGN.md) establish the intended behavior. Implementation candidates are in the [prioritized follow-up](../active/lease-workflow-audit-follow-up.md).

## Environment and results

- A packaged build and generated contract check passed. Tests used fresh, disposable local SQLite workspaces. Chromium used the packaged app on loopback ports 18744/18745. Additional API and browser checks used a freshly seeded demo on loopback port 18746. Fixture URLs below are evidence references and are temporary.
- Backend: 160 passed across the Lease module, core Finance workflow tests, and late-fee preview tests.
- Browser: 51 of 53 passed in the Lease and Inspection and Lease Ending specs. Two assertions failed again in isolation. The related Money and Late Fees run passed 5 of 6. The original assertions, observed behavior, and independent checks are recorded below.
- Two disposable test copies aligned only the heading order and desktop panel-width assertions with the observed layout. Both passed, including signed terms, operating-note correction, deposit suggestions, the late-fee void actions, narrow reflow and the accessibility checks. The tracked tests were left untouched.
- Hosted and Operator Portal behavior, real provider integrations, the full app test suite, and every permutation of timezone, recovery, and lifecycle state were outside this test run. A passing row indicates the listed scenarios were exercised.
- All audit listeners were stopped. Synthetic records and temporary test copies stayed in disposable directories. Existing workspaces and tracked application and test code were left unchanged.

## Branch matrix

| Boundary | Exercised branches and expected result | Result |
| --- | --- | --- |
| Directory and entry | Named rentals/tenants, property tenancy links, status filters, narrow cards, stale cursor restarts, standalone and property-prefilled entry, unavailable tenant/Space reads | Pass |
| Draft | Create residential/commercial drafts, editable defaults, exact USD cents, CAD replacement entry, fixed/open-ended dates, initial term change, add/edit/remove participant, foreign child rejection and draft recovery | Pass for listed happy paths. Moving a lease and its participant dates together hit F1. |
| Signing | Immediate and future occupancy, original past signing and move-in, past contract end, mistaken vacancy correction, stale Space revision, tenant/readiness validation, and no automatic Finance entries | Pass on exercised branches |
| Renewal and replacement | Option edit, decision and corrected decision, linked successor, continuous occupancy, late handoff, new tenancy after actual vacancy, voided attempt, signed successor versus termination | Pass on exercised branches. Unavailable predecessor handling remains a source-observed opportunity. |
| Termination | Request, proposal, acceptance, counterproposal, withdrawal, rescission, decline, normal end with unresolved request, early vacancy, and accepted completion | Command and ordinary browser flows passed. Accepted handoff drops out of the top action panel (F3). |
| Ending or correcting | On-boundary and later closure, early move-out, remove mistaken vacancy, correct final vacancy, invalid or stale date, and route to inspection, rent and deposit | Pass on exercised branches |
| Void or replace | Draft void, same-day void without settled work, active deposits/rent/finalized inspection blockers, signed successor protection, missing child and original receipt replay | Pass on exercised branches. Some blocker messages lack a matching source link. |
| Signed clauses, notes and evidence | Actual days, 30-day month and full-price partial calculations, signed terms, operating-note create/correct, exact-match evidence recovery, unavailable document, contextual file details | Backend and browser actions passed after a disposable layout-assertion adjustment (F5). The correction form lacks original context (F2). |
| Lease-to-Money | Preview and confirm synchronization, request changes invalidate review, receipt allocations, full-price partial and zero-charge extension, late-fee policy/assessment/payment, interest review, early settlement and move-out handoff | Passed on listed Money scenarios. The full late-fee void flow passed in a disposable copy after updating the width assertion (F5). |
| Inspection | Move-in/out setup, templates, observations, evidence, participant acknowledgment boundaries, correction/comparison, finalization, and unavailable inspection read | Pass |
| Durability and recovery | Stale Lease/Space revisions, duplicate creation, original receipts, rollback on failure, bounded reads and encrypted restore of lease histories/documents | Pass on exercised fixtures. Direct Chromium participant lost-reply probe passed despite F6. End-to-end restore of a full successor chain across all consumers remains unverified. |
| Read-only actions | Set the local bootstrap response to read-only and open a signed lease with a late-fee policy | Fail. Three write affordances remain available (F4). Backend authorization was not exercised with this fixture override. |

## Confirmed findings

### F1. Moving both draft dates and participant dates requires a workaround

1. On a vacant synthetic rental, create a draft for December 26, 2026 through January 25, 2027 (exclusive), with one participant inheriting that range.
2. Move contract start, occupancy start, and contract end seven days later using **Edit lease**. Alternatively, attempt to update the participant to that full new window first.
3. **Expected** · Review the dependent dates together and save a valid resulting draft in one operation.
4. **Actual** · Lease PATCH returned HTTP 400 `lease_validation` with “Participant dates must fall within the lease contract.” Participant PATCH returned HTTP 400 with “Participant end date must follow its start and remain within the contract.” The lease remained at revision 1. These validations correctly reject each intermediate state. The operator has no direct combined edit and must stage date changes or remove/re-add a participant.
5. **Evidence** · [Draft lease fixture](http://127.0.0.1:18746/leases/1446cfa9-f2a7-44a5-a11c-a248cc3514e0), `POST /api/leases` → 201, then `PATCH /api/leases/{id}` and `PATCH /api/leases/{id}/participants/{participant}` → 400. API-only probe. [Draft validation](../../application/apps/server/app/modules/leases/application/service.py#L616) · [Participant validation](../../application/apps/server/app/modules/leases/application/service.py#L2767)

### F2. Operating-note corrections hide the note being corrected

1. Save an insurance note with an effective date and reference. Open **Operating note history** and choose **Correct operating note**.
2. **Expected** · Show the original category, effective date, text and reference. Allow a corrected replacement and request a reason.
3. **Actual** · Category and text open blank. The original note and reference are absent, and the correction follows the new-note date initialization. The original note remains in history.
4. **Evidence** · [Maple House fixture](http://127.0.0.1:18746/leases/6ae8f6aa-71cb-42ee-86df-70bb1dc87da3), note POST → 200, lease document GET → 200, tested at 390 px. No browser console errors in this probe. [History action](../../application/apps/web/src/workflows/leasing.tsx#L1655) · [Correction defaults](../../application/apps/web/src/workflows/leasing.tsx#L2315)

### F3. Accepting an agreement removes the top next action

1. On a signed lease, record a termination request and a dated proposal. On Lease Details, confirm **Next action** shows “Termination response due.”
2. Accept the proposal and reopen the lease before the scheduled departure.
3. **Expected** · Replace the proposal prompt with the accepted agreement's next step and date. Link to the exact accepted case or recorded-vacancy review.
4. **Actual** · The top panel disappears. A completion button remains in the Early termination section and Lease ending refers the operator back above. The acceptance committed successfully.
5. **Evidence** · [Birch Townhome fixture](http://127.0.0.1:18746/leases/edd44498-b158-4f77-8fd3-e999298bc73e), proposal POST → 201, accept POST → 200, lease page GET → 200. Tested at 390 px with zero browser console errors. [Next-action selection](../../application/apps/web/src/workflows/leasing.tsx#L765)

### F4. Read-only pages present actions that require write access

1. In a local browser fixture, return HTTP 200 from `GET /api/operator/bootstrap` with `canWrite: false`. Open a signed lease with an active late-fee policy.
2. **Expected** · Allow history and record navigation in read-only mode. Keep **Add task**, **Record conversation**, and **Change policy** available on an eligible signed lease in a writable workspace. Tasks and conversations are separate linked records. Policy changes create effective-dated Finance versions. The signed lease terms and the policy versions used by existing assessments stay intact.
3. **Actual** · **Add task**, **Record conversation**, and an enabled **Change policy** remain visible. **Attach lease document** correctly disappears. No mutation was attempted in this probe.
4. **Evidence** · [Birch fixture](http://127.0.0.1:18746/leases/edd44498-b158-4f77-8fd3-e999298bc73e); browser-only bootstrap override on the disposable local app. [Header actions](../../application/apps/web/src/workflows/leasing.tsx#L879) · [Late-fee policy actions](../../application/apps/web/src/workflows/late-fees.tsx#L1257)

### F5. Lease hierarchy and desktop layout no longer match documented expectations

1. Open any signed lease with terms. Compare document order and compare Dates and occupancy and Lease terms at 390, 900 and 1440 px.
2. **Expected** · One consistent reading order, with the full-row Dates and occupancy and Lease terms panels previously requested. The existing browser contract expects both full-row panels and Lease terms before Rent and deposit.
3. **Actual** · Document order is Dates and occupancy → Rent and deposit → Lease terms. In the 1440 px layout, Dates and occupancy measured about 684 px and Lease terms 1206 px. Current CSS places Dates and occupancy beside Rent and deposit on wide screens. Two tracked tests stop at these assertions before their remaining actions. A product layout choice is required before changing the assertions.
4. **Evidence** · Packaged `/leases/{id}` fixtures in [signed terms test](../../application/apps/web/tests/lease-ending.spec.ts#L652) and [late-fee responsive test](../../application/apps/web/tests/late-fees.spec.ts#L688), and [desktop CSS](../../application/apps/web/src/style.css#L4128). No failed write is indicated by these assertions.

### F6. Participant removal recovery test uses an old button name

1. Open **Remove lease participant** on a draft and check confirmation.
2. **Expected** · The test activates **Remove participant**, loses the successful response, checks the original result, and reloads it.
3. **Actual** · The tracked test waits for **Remove lease participant** as a button and times out before DELETE. A separate browser probe used the displayed label and verified the lost-response path: one DELETE returned 200 before the reply was interrupted, the original operation GET returned 200 and matched, and the receipt remained available after reload.
4. **Evidence** · [Removal test](../../application/apps/web/tests/leasing-inspections.spec.ts#L1511) and [draft fixture](http://127.0.0.1:18746/leases/1446cfa9-f2a7-44a5-a11c-a248cc3514e0). One participant remained after the disposable test. The intentionally aborted browser response is part of the verification.

## Source-observed follow-ups

These findings were identified from the current branches and have acceptance criteria in the plan. They were not reproduced in every consuming UI.

- Dependent clauses silently change when the draft moves to weekly, open-ended or commercial. Restore an explanation and distinguish a deliberate clear from an automatic dependency change. [Draft changes](../../application/apps/web/src/workflows/lease-fields.tsx#L646)
- A failed predecessor read replaces a renewal form with an alert and offers no retry or saved-form action in the error branch. [Workflow error handling](../../application/apps/web/src/workflows/leasing.tsx#L2257)
- Property → Leases only prioritizes past-start drafts for **Continue draft**. An eligible rental with a current or future draft can still lead with **Start lease draft**. [Property lease actions](../../application/apps/web/src/shared/context-reads.tsx#L1107)
- Correction/void guidance lacks reason-specific destinations, including occupancy, inspection and accepted-termination blockers. [UI blockers](../../application/apps/web/src/workflows/leasing.tsx#L1576) · [Eligibility checks](../../application/apps/server/app/modules/leases/application/service.py#L1113)
- The rental link opens the Units index even when the lease identifies a specific suite. [Lease property links](../../application/apps/web/src/workflows/leasing.tsx#L1807)
- A conflicting rent schedule shows an aggregate date-range error instructing the operator to review charges, checks and payments. The preview gives no precise worklist for those records. [Planner conflict](../../application/apps/server/app/modules/finance/application/service.py#L876)
