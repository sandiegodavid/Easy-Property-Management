# Lease workflow audit follow-up

LEASE-001 follow-up from the December 6, 2026 [workflow audit](../ui/lease-workflow-test-results-2026-12-06.md). See the [implementation checkpoints](#implementation-checkpoints) for delivered changes and verification. The [Lease module guide](../modules/leases.md), [Finance guide](../modules/finance.md), and [operator workflow standards](../ui/operator-experience.md) retain ownership.

## Batch 1. Finish the work the current page starts

| Order | Priority | Improvement | Acceptance criteria |
| --- | --- | --- | --- |
| 1 | P1 | **Edit dependent draft dates together** (F1) | Preview the old and proposed lease and occupancy dates beside each affected participant. Let the operator move matching ranges with the contract and adjust manually entered ranges deliberately. Validate and save the reviewed set atomically under the Lease revision. Keep participant IDs and the initial term linked. Fail with named conflicts and retain input on stale or invalid data. |
| 2 | P1 | **Honor read-only access across Lease Details** (F4) | Keep **Add task**, **Record conversation**, and **Change policy** available on an eligible signed lease in a writable workspace. Tasks and conversations are linked records. A policy change creates an effective-dated Finance version and preserves the versions used by existing assessments. All three actions preserve the signed lease terms. Gate write controls in a read-only workspace and keep linked records and policy history viewable. Test both permission states and a capability change while a form is open. Keep server authorization authoritative. |
| 3 | P1 | **Keep the next action through accepted termination** (F3) | Show the current step and agreement date after acceptance. Before move-out, lead with the scheduled agreement and recorded-vacancy review. Once the actual date is known and completion is eligible, lead with the exact completion action. Distinguish replacement proposals and blockers. After completion, lead to the applicable follow-up. Check that Home, Leasing and the lease agree on time-sensitive work. |
| 4 | P2 | **Review one stable lease layout** (F5) | Use full-width Dates and occupancy and Lease terms in document order, with responsive field columns. Put signed facts before financial administration. Keep an applicable next action visible near the header. Separate responsive assertions from business-action tests so a visual reordering cannot hide a downstream regression. Recheck the page at 390, 900 and 1440 px in both themes. |
| 5 | P2 | **Repair the participant lost-response contract test** (F6) | Use the current button label. Verify that a single committed removal can be found from Unfinished forms, reloads as a completed receipt, and never dispatches another DELETE. Retain the foreign/missing-child denial for a fresh direct URL. |

## Batch 2. Make edits and handoffs self-explanatory

| Order | Priority | Improvement | Acceptance criteria |
| --- | --- | --- | --- |
| 6 | P2 | **Show the original in operating-note correction** (F2) | Display the original record above editable replacement fields, prefill its category, effective date, text and reference, and keep the reason required. Show the supersession link in history. Check a stale target, a superseded note, resume and replay. |
| 7 | P2 | **Explain dependent changes before saving draft terms** | Announce the change when monthly to weekly replaces a 30-day rule, when open-ended clears an ending clause, or when Commercial clears residential-only policies. Keep the resulting value visible. Preserve choices through recovery, and update inherited date fields only while they still follow their default. Test deliberate clears, explicit zero, and rejected combinations. |
| 8 | P2 | **Recover unavailable predecessor or readiness reads in place** | On renewal or signing source failure, show a specific retry action and an available record or recovery exit. Keep saved inputs and lineage. Load suggestions when verified and do not let an unverified predecessor silently become an unrelated lease. |
| 9 | P2 | **Lead with an existing draft for the rental** | Offer Continue draft for a valid current, future or historical draft. If several qualify, show the latest and let the operator choose another. Keep a deliberate alternate draft path where appropriate. Resolve candidates in bounded property-level reads, independent of active filters or pagination. |
| 10 | P2 | **Show affected records when rent synchronization is blocked** | Show the approved boundary, overlapping rent periods, amounts already received and linked checks when applicable. Provide links to the exact records for explicit correction. Return bounded typed blocker data and actionable copy for conflicts and the single-day minimum. Confirm a rejected or stale preview creates no expense, receipt, charge or coverage entry. |

## Batch 3. Finish navigation and source guidance

| Order | Priority | Improvement | Acceptance criteria |
| --- | --- | --- | --- |
| 11 | P3 | **Link correction and void blockers to the right record** | Use reason-specific destinations for rent, deposit, inspection, occupancy, successor or accepted termination. Deep links should arrive with the record heading visible. Keep blockers readable when the linked service is unavailable. |
| 12 | P3 | **Open the exact rental or suite from Lease Details** | Use the existing selected-rental navigation and restore focus to the originating rental link. Verify a multi-suite office, a whole home, and direct or refreshed URLs. Give document regions human-readable accessible names while keeping any needed unique identifiers internal. |

## Verification matrix

| Area | Focused acceptance |
| --- | --- |
| Happy paths | Standalone and property-prefilled drafts, move dates together, residential/commercial signing, past or future occupancy, all three proration methods, note correction, approved agreement and move-out, exact suite navigation. |
| Invalid combinations | Incorrect participant range and signed draft edits, stale Lease and Space, old note already replaced, unavailable predecessor, read-only access, accepted termination with a signed successor, shorter or one-day rent boundary. |
| Retry and rollback | One combined draft write and receipt under retries, no partial changes when a participant or term fails, preserved input, no duplicate participant removal, no Finance side effects from rejected preview. |
| Persistence and backup | Fresh baseline, preserved term and participant identifiers across date adjustments, retained note and lifecycle history, restore a complete predecessor/successor chain with its result and linked occupancy. |
| Query budgets | Bounded draft lookup and typed Money conflict summaries. Avoid per-card source requests. |
| Browser and cross-workspace | Confirm semantic reading order, themes, wrapping and keyboard at three widths. Recheck document upload/recovery, full late-fee void sequence, Home and Money links, and contextual scroll/focus. Hosted smoke remains part of release qualification. |

Lease amendments before lease end, automatic month-to-month conversion, creating a continuous successor for an open-ended predecessor without a recorded contractual boundary, electronic signing, and posting terms to a tenant or owner portal remain separate product decisions. The plan keeps signing, actual occupancy, Finance and inspection decisions independent.

## Implementation checkpoints

| Batch | Delivered |
| --- | --- |
| 1. Draft dates, permissions and next action | A draft patch can save reviewed participant dates with lease and occupancy dates under one revision. The write retains participant and term IDs and records audit effects. Eligible writable signed leases retain Add task, Record conversation and Change policy. Read-only Lease Details retains the recorded facts and hides those write controls. Accepted termination shows the scheduled or recorded move-out and completion handoff, and Home and Leasing include the accepted move-out date in review selection. Dates and occupancy and Lease terms use full-width rows before Rent and deposit. The lost-response test uses the current removal control. |
| 2. Edit and handoff context | Note correction loads the original via a lease-scoped read, prefills replacement fields and requires a reason. Draft forms explain automatic clause changes, and unavailable lease reads offer a retry. Property lease and unit views use the latest eligible draft and bounded options for other drafts. Rent preview returns typed conflicts with affected periods, received amounts and prepaid check links when available. |
| 3. Source links | Corrections and voiding link to the appropriate occupancy, move-out, inspection or Money records. Lease Details opens the exact rental and participates in contextual focus restoration. Document region names use the visible titles. |

All changes use the current schema. The implementation introduces no migration or hosted rollout.

### Verification checkpoint

- 161 focused Lease, Finance and late-fee backend tests passed. The focused property-summary/query-budget test passed separately. Follow-up runs verified the detailed rent conflict projection and restored a continuous renewal’s linked occupancy and original signing receipt from an encrypted backup.
- All 54 tests in the Lease and Inspection and Lease Ending Playwright specs passed. The final 10-test rerun against the rebuilt app also passed, covering the weekly proration change, read-only controls, accepted termination, bounded property draft choices, and rent conflict navigation.
- Ruff lint and format, frontend lint, formatting and type checking, generated contracts, and the packaged build passed. Browser runs used disposable local stores. Hosted behavior remains release qualification.
