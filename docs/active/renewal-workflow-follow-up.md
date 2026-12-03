# Renewal workflow follow-up

Review proposal for LEASE-001, December 5, 2026. See the [workflow evidence](../ui/renewal-workflow-test-results-2026-12-05.md), [Leases module guide](../modules/leases.md), and [earlier delivery checkpoint](leasing-workflow-remediation-checkpoint.md). Implementation checkpoints are recorded below.

| Batch | Slice | Acceptance criteria |
| --- | --- | --- |
| 1 · Occupancy and recovery | [R1 · Continuous handoff](#checkpoint-1-occupancy-and-recovery) | Apply the same predecessor-owned timeline checks when recording a continuous renewal before, on, or after its start date. Readiness previews the predecessor and successor and the date occupancy changes hands. The signed date reflects what happened. The transition commits under the existing Lease and Space revisions, with one retained original result and no vacancy or move-out. Block other occupancy owners, contradictory intervening history, and an accepted termination. |
| 1 · Occupancy and recovery | [R2 · Voided successor](#checkpoint-1-occupancy-and-recovery) | Let the original lease create a new linked draft after its prior successor is void, while still exposing the voided record in history. One non-void successor may hold the active link. Concurrent attempts resolve to one draft, and retries return the remembered original receipt. Voiding a future signed successor preserves the existing safe reopening of predecessor occupancy. |
| 1 · Occupancy and recovery | [R3 · Competing exit](#checkpoint-1-occupancy-and-recovery) | Recheck successor occupancy before accepting an old lease's early termination. For a signed successor that has yet to start, explain where an eligible scheduling error can be voided before recording the actual exit. When terms are already in effect, direct the operator to the lease that owns occupancy for the relevant date. Keep drafts, open proposals and real move-out separate. |
| 2 · Status and attention | [R4 · Authoritative handoff status](#checkpoint-2-status-and-attention) | Distinguish exercised option, saved draft, signed future handoff, completed handoff, voided attempt, and a linked new tenancy following a real vacancy. Derive active occupancy from the Portfolio timeline. Keep completed handoffs visible if the successor later ends, and remove former leases from the Current leases only filter after the handoff. Keep contractual history intact. |
| 2 · Status and attention | [R5 · Actionable attention](#checkpoint-2-status-and-attention) | Align Home, Leasing and Lease detail around the next action. Distinguish notice from response, and show create/reopen/sign when an unsigned successor needs work. Replace the predecessor's obsolete renewal prompt after compatible signing and make the prompt actionable again after a void. Link to the relevant option or successor. Preserve the bounded directory and Home reads. |
| 3 · Decisions and operator handoff | [R6 · Renewal records and dates](#checkpoint-3-decisions-and-money) | Align the UI and server on which lifecycle states may add, edit, decide, or create a successor. Decide how to record historical outcomes on ended leases and correct mistaken decisions with a retained history. Display the actual decision date and preserve the original offer notes. Reject future actual decision dates using the property's day. Warn about apparently inconsistent deadlines without deriving legal rules. |
| 3 · Decisions and operator handoff | [R7 · Alternate terms](#checkpoint-3-decisions-and-money) | Explain the signing effect of a gap, overlap, changed primary party, or open-ended predecessor while the draft is being reviewed. Confirm a supported route for a genuine new tenancy after exit, and decide how to record a new agreement after an open-ended term while occupancy continues. Label a missing fixed end as such. Review carried terms and participants, including stale or ineligible identities when present. |
| 3 · Decisions and operator handoff | [R8 · Money handoff](#checkpoint-3-decisions-and-money) | Show the predecessor's final rent coverage and the successor's rent setup together after signing. Identify any outstanding predecessor checks or deposit balance with links to the right records. Make the difference between an agreed deposit amount and the balance actually held visible before entering a new receipt. Keep any schedule generation and deposit handling explicit in Finance. |

## Validation matrix for implementation

| Area | Required coverage |
| --- | --- |
| Happy paths | Residential and commercial renewal before, on and after the boundary. Exercise, create, resume, sign, view both leases, then record an actual later move-out on the successor. Verify declined, expired, withdrawn and undecided options and an eligible real vacancy followed by a new lease. |
| Invalid combinations | Earlier/later dates, shifted occupancy start, different primary party, open-ended predecessor, intervening vacancy/another tenancy, archived or ineligible inputs, competing termination in both command orders, voided predecessor, stale command URLs, future decision date and deadlines across local midnight. |
| Retries and rollback | Concurrent draft creation, stale Lease and Space revisions, lost responses for decision/draft/sign/void, duplicate action replay, and injected Portfolio failure. Verify occupancy, Lease state, revision, receipt and audits remain consistent. |
| Persistence and recovery | Record before/after and voided lineage in the audit history. Verify encrypted restore of both leases, the option, active and voided lineage, occupancy bounds, and original command responses. |
| Read and Money boundaries | No per-row Lease/Space queries, no new reads on unrelated pages, filter and paging stability, Home due-date stability, no automatic rent/deposit/check writes, and explicit Money setup and review across both leases. |

## Adjacent test maintenance

Update the existing standard termination test to use the current completion date and confirmation labels. The unmodified test times out before submitting. A temporary copy with the current labels completed the workflow and verified the terminated state.

## Checkpoint 1. Occupancy and recovery

Implemented December 5, 2026. The signed-lease command and action-readiness use the same eligibility checks before, on, and after the handoff. A verified vacancy follows the new-tenancy path. Voided drafts and voided future signed successors remain in linked history and release the slot for a new active successor. The termination command checks signed successors before accepting an agreement. Existing Lease and Space revision checks and command receipts still protect all writes.

## Checkpoint 2. Status and attention

Implemented December 5, 2026. Portfolio's dated occupancy periods establish current lease membership on the property and distinguish signed future handoffs and completed continuous handoffs on lease detail. Home and Leasing distinguish notice, response, creating a successor, and reviewing a draft. The signed handoff resolves the prior lease's obsolete renewal review, while an independent termination deadline remains eligible. Home retains the property-local 30-day Needs action window and the existing 7, 30 or 90-day Upcoming choices.

## Checkpoint 3. Decisions and Money

Implemented December 5, 2026. Executed and normally ended leases can retain or correct historical decisions. Correction uses explicit confirmation before a live successor is linked, and the audit records the previous and corrected outcomes. Decision notes come from the retained command, and the offer notes stay with the option. Future actual decision dates are rejected using the property's local day. Draft review identifies date and primary-party mismatches and explains the real-vacancy path. Continuing occupancy on an open-ended predecessor stays blocked until there is a recorded contractual boundary or a separately designed way to record that agreement, including its effects on final rent. The signed successor links to prior rent, pending checks and deposits and provides its own Money setup and review. Finance actions remain explicit.

## Validation checkpoint

The final focused run passed 107 Python tests and six packaged Chromium tests. Ruff lint and format, frontend lint and format, type checking, and generated contract checks passed. The packaged Chromium selection covers Home-to-source navigation, renewal add/edit/decline, exercised prefill, linked signing with no move-out, Home reminder clearance, the Money review, normal termination, and stale Space revision review. Lease tests now cover late continuous signing and replay, separate occupancy after a recorded vacancy, voided-attempt history, termination conflicts, and audited decision correction. Focused testing does not establish commercial renewal, encrypted restoration of the entire successor chain, or hosted behavior.

An adjacent Operator context test expects SQLite to report a covering-index search for communication links. The assertion also fails with the previous Lease summary query restored in memory. The communications query was left outside this change.
