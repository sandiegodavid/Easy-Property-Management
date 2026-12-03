# Leasing workflow remediation checkpoint

[Remediation plan](leasing-workflow-remediation.md) · [Operator manual](../../manual/leases-and-inspections.md)

See the [follow-up design](leasing-workflow-follow-up.md) for the remaining proposals and their acceptance criteria.

| Slice | Delivered |
| --- | --- |
| Find and create a lease | Leasing filters by named property, rental, tenant, and status. The rental filter participates in the existing directory cursor scope. Drafts start with the property and rental and use tenant name lookup. Choosing a property with exactly one active rental selects it automatically. Properties with multiple active rentals require an explicit choice. Selecting a rental defaults the editable lease type to Residential for homes and Commercial for offices and suites. Resumed, renewal, and replacement drafts retain an existing type. New drafts default the first participant to Primary tenant or Business signatory based on the lease type. Manual and existing roles are retained. New occupancy and first-participant start dates follow the lease start until edited. The first participant’s end date follows the last covered day until edited, using an exclusive end in storage. Existing dates are retained. Monthly rent defaults to an editable due day of 1. Weekly rent hides and omits the day of the month. Optional dates and notes can be cleared directly in the draft fields. The Participants heading includes Add participant. Individual rows use singular headings with the lower-emphasis Remove participant action. Each row starts with tenant lookup and role, followed by two date fields that share a line when there is room. Draft rent and deposit accept exact USD amounts and keep integer cents in the request. New lease drafts set USD automatically and ask for new amounts when a copied or resumed draft used another currency. Fixed terms use the final covered day in the form and the existing exclusive boundary in storage. Selected IDs and valid amounts use the existing unfinished-form recovery. |
| Show the next action | Draft signing highlights the data gaps visible from the lease and rental records. Edits sit with the dates, terms, participants, and documents they change. Signed leases retain server-side eligibility checks when corrections or voiding are submitted. |
| Connect rent and reporting | Signed leases offer schedule setup, a retry after a failed schedule read, or a direct link to existing rent. Lease transactions remain available for ended and terminated leases. The reporting handoff links to the property with the selected date range. |
| Guide renewal and exit | Exercised options open a separate reviewable draft prefilled from the option and prior lease. Negotiated termination offers acceptance only with an open proposal and one completion action after acceptance. The move-out handoff opens lease-filtered Deposits. |
| Simplify inspections | The lease offers Start or Resume for the relevant inspection type, and offers condition comparison once both prerequisite reports are finalized. The report and deposit operations retain their separate save and confirmation paths. |

## Validation

- 37 focused Playwright tests passed across Leasing, inspections, the Home return path, Money, and the saved lease draft. The focused draft regression also covers a single active rental, multiple active suites, and a sole active suite alongside an archived suite.
- Three focused server tests passed for directory filtering, bounded reads, and continuation scope.
- Frontend lint, formatting, type checking, wheel packaging, and generated contract checks passed. Ruff lint and formatting passed for the changed Python files.

The backend continues to enforce participant identity, occupancy, and financial activity restrictions at submission. The reviewed scope is local and uses disposable test records.

## Follow-up delivery

[Follow-up design and acceptance criteria](leasing-workflow-follow-up.md)

| Slice | Implementation |
| --- | --- |
| P1 · Signing, dates, corrections, exit and inspection comparisons | Lease readiness reports signing blockers and the current property-local date. The workflow explains why correction or voiding is unavailable. Normal ending yields to an accepted termination, and actual move-out must be entered explicitly. Lease ends on displays an inclusive date. Inspection matching only proposes unique pairs, with changed condition left for an operator decision. |
| P2 · Renewal, Money and move-out | A successor link is stored in the immutable creation command and checked in the same transaction as draft creation. A continuous renewal closes the original occupancy period at the successor boundary without creating vacancy. Home and the Lease directory derive their review dates from the same lease, renewal and proposal facts. Finance supplies rent coverage, gaps and end-of-tenancy review counts. Move-out links to the applicable inspection, rent, checks and deposit records. |
| P3 · Directory, draft review and evidence | The directory shows named participants in one batched lookup, supports earlier pages and retains the initiating card. Drafts show possible existing leases on the selected rental. Inspection reports distinguish move-in from move-out and show the work left before finalization. Lease and termination documents open their retained details inline. |
| Existing signed lease | Create or resume a draft, review the historical occupancy, and use Record signed lease. Supported starts are unrecorded and compatible manual occupancy, including when move-in predates the rental's initial unknown period. Contradictory or changed periods require source review. Lease and Portfolio write once with an immutable receipt. Money setup is separate and can start on the first day of a later period. |

No database schema changes. This pass leaves mid-term amendments outside the follow-up scope.

### Follow-up verification

The focused Python run passed 97 cases across Lease, Home composition and Finance schedule and receipt contracts. The historical-entry browser scenarios cover a move-in before rental setup, blocking contradictory occupancy without changing either record, checking the original result after a lost response, and starting rent tracking with a later period. The renewal browser scenario covers reopening the linked draft and executing without recording move-out.

The packaged build passed 41 focused Lease, inspection and lease-ending Playwright tests and two focused Home and Money handoff tests. Both historical-lease browser cases passed again after adding the original entry timestamp to Dates and occupancy. Ruff lint and formatting, frontend lint and formatting, TypeScript checking, and contract generation checks passed.

### Existing lease entry refinement

The form identifies lease details and occupancy review as two steps. The saved details offer a direct link to occupancy and signing date review, including after resuming a past move-in draft from Unfinished forms. The review offers a link to edit dates and shows the rental timeline link when occupancy needs correction. Five focused Playwright tests passed, covering the direct path, draft recovery, conflicting occupancy, lost-response recovery with later rent setup, and ordinary lease drafting.

### Property lease entry eligibility

The Property Leases tab hides **Start lease draft** for rentals with current lease-owned occupancy. **View lease** stays available. Eligibility uses the rental's current occupancy independently of the displayed lease page. Five focused Playwright tests passed, including the recorded past move-in in both lease scopes, draft-only rentals, and grouped lease pagination.

For a rental eligible to start a lease, **Continue draft** replaces **Start lease draft** when a draft has a contract start or move-in before the property’s current local date. The collection resolves the most recently created qualifying draft per rental in one batched read, independently of the lease filter and page. The existing draft’s **Signing** section handles recording a signed lease after move-in. Focused Playwright coverage verifies both lease scopes, the handoff to the same draft, and recording and reconciling that lease. The focused server check covers the independent draft lookup and query budget.

The property’s creation action sits on Property → Leases. Rental cards on Property → Units use the same batched draft lookup and link to existing records through **Continue draft** or **View lease** when applicable. The focused browser regression covers a vacant rental, a past-start draft, and a recorded lease.

### Correct vacancy before signing an existing lease

The occupancy review shows the date of a conflicting vacancy and explains why signing is unavailable beside the submit button. A direct link opens the existing audited correction form and the confirmation links back to the same signing workflow. A confirmed current manual occupied period can establish the same tenancy after an unrecorded span. The lease and occupancy are saved together from the original move-in date. Recorded vacancy and competing transitions still block the write.

Five focused Playwright tests passed, including correction and signing for move-ins before and on the rental setup date. The tests verify that the blocked attempt preserves both revisions, and that the corrected timeline uses the original move-in date. Seven focused server tests passed for occupancy timeline writes, local dates, and replay.

### Existing lease signing flow

The same **Record signed lease** action opens and focuses **Review occupancy** for a past move-in. The review shows the actual move-in and current occupancy together. Editing lease dates from the review keeps the actual move-in label and offers a return link to the same signing step after saving. Returning loads the saved date before signing. Drafts recovered from Unfinished forms use the same **Review signing requirements** link as newly saved drafts.

**Correct occupancy** displays the original effective date as a fixed value. Saving or submitting an editable correction uses the selected period’s date, including when the unfinished form retained a date entered in the older form. The status, note, and reason carry through recovery. The signing review continues to use the draft’s actual move-in date.

### Unified lease signing

One lease draft and signing command accept past contract dates. A supplied end date follows the start date, and an actual move-out is recorded separately. The signing transaction derives the occupancy path from the rental’s local date and preserves the original receipt on retry. The retired signing form and endpoint were removed. Eleven focused Playwright tests passed, covering date order, past contract dates, draft recovery, vacancy correction, signing today or after move-in, renewal, and stale timeline checks.
