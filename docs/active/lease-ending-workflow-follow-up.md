# Lease ending workflow follow-up

Review proposal for LEASE-001, December 5, 2026. See the [workflow results](../ui/lease-ending-workflow-test-results-2026-12-05.md), [plain-text comments](../pending_code_review_comments/LEASE_ENDING_WORKFLOW_2026-12-05_REVIEW_COMMENTS.txt), and [Lease module guide](../modules/leases.md).

| Priority and batch | Slice | Acceptance criteria |
| --- | --- | --- |
| P1 · Lifecycle | [E1 · Close outdated negotiations](#e1-implementation-checkpoint) | Normal end preserves and explicitly closes any unresolved negotiation. Replayed commands return the original result. An ended lease cannot acquire a new accepted agreement via stale or direct commands, and its final rent cannot take terms from a stale proposal. |
| P1 · Lifecycle | [E2 · Separate departure and agreement](#e2-implementation-checkpoint) | Decide the operator path for a verified early departure while contract responsibility remains unresolved. Portfolio records only verified vacancy and Finance receives only applicable contractual facts. Agreed early termination still follows the accepted agreement. |
| P1 · Lifecycle | [E3 · Correct accepted agreements](#e3-checkpoint-accepted-agreement-changes) | Define who can rescind or supersede an accepted agreement and the effect on rent. Preserve accepted versions and explicit audit history. Enable recovery to either ordinary ending or completion under a valid agreement. |
| P2 · Operator review | [E4 · Validate and explain dates](#e4-checkpoint-date-and-occupancy-review) | Show last contractual day, agreed or expected dates, actual vacancy boundary, and local today in context. Actual dates require explicit entry. Acceptance cannot be future-dated. Show renewal or occupancy conflicts before saving and provide a source record link. |
| P2 · Operator review | [E5 · Correct completed move-out](#e5-checkpoint-move-out-correction) | Preview and audit date corrections under the existing Lease and Space revisions. Prevent corrections that would overlap later occupancy or contradict finalized inspection or Finance evidence without prior reconciliation. |
| P2 · Finance and inspections | [E6 · Show unfinished work](#e6-and-e7-checkpoint-exit-follow-through) | The completed exit shows the inspection, coverage gaps, final-rent boundary, outstanding checks, and deposit stage with the right next actions. Agreed fees remain context for explicit Finance actions. Indicate counts and truncation alongside bounded previews. |
| P2 · Finance and inspections | [E7 · Bound the reads](#e6-and-e7-checkpoint-exit-follow-through) | Read lease-level exit summaries using one bounded Finance call, preserving the current amount and date rules and linking directly to underlying records. |
| P2 · Validation | E8 · Cover maintained entry points | The browser exercises normal ending and accepted-case completion with their current controls, plus stale commands, original-result recovery, and the downstream review. |

## Validation matrix

| Area | Cases |
| --- | --- |
| Valid transitions | Fixed term on the first vacant day and later; open-ended ending; recorded early departure with unresolved agreement; accepted agreement then completion; continued occupancy and signed renewal; void before move-in. |
| Invalid combinations | Future actual dates and dates at or before occupancy start; future recorded acceptance; early normal end; normal end with accepted agreement; stale proposal decisions after normal end; future or current successor; missing or incompatible occupancy. |
| Recovery and atomicity | Duplicate submissions, lost responses, competing end and acceptance, stale Lease and Space revisions, Portfolio rollback, and replays after eventual correction. |
| History and downstream | Accepted agreement correction, completed move-out correction, encrypted restore, new occupancy after vacancy, missing or finalized inspections, rent gaps or charges beyond responsibility, pending checks, deposits with every existing settlement state, and bounded previews. |

## Review checkpoint

Saved at 2% weekly usage remaining. No source or test code changed. The service probe confirmed stale-proposal acceptance after a normal end, and 52 focused Python checks passed. Chromium passed eight cases. Its normal-end case found an outdated selector before submission. A clean normal-end browser rerun, the full downstream handoff, and a complete encrypted restore remain unverified.

## Implementation handoff

The operator approved all seven findings and the adjacent browser test should be updated as part of validation. At the original handoff, implementation had not started because the account was at the repository's 2% weekly stop threshold. The user later requested item 1 as a standalone change.

- For a verified early departure before agreement, end physical occupancy while retaining the signed lease and its contractual rent schedule. The actual vacancy date must not cap scheduled rent by itself. Show that termination is unresolved. When an agreement sets a different responsibility date, identify charges and checks for explicit Finance review.
- Before completion, allow an accepted agreement to be replaced or rescinded with audit history. A replacement becomes the only effective accepted agreement. Rescission restores the original lease terms and leaves any verified vacancy on record. Handle post-completion changes through the audited move-out correction slice.
- Start with the lifecycle and Finance boundary, then deliver date review, correction, and bounded exit follow-through. Rerun the normal-end browser scenario with current selectors and verify the downstream effects and encrypted restore.

## E1 implementation checkpoint

Item 1 was implemented as a standalone change. Normal ending withdraws requests under negotiation and their open proposals in the same transaction as the vacancy, Lease revision, and original command receipt. The audit reason is `lease_ended`. Countered and other previously closed versions remain in history. Fresh writes must still find an executed parent lease, and Finance selects termination responsibility only when the case and parent lifecycle agree.

The regression tests cover rollback on a stale Space revision, receipt replay, retention of countered terms, rejection of late proposal writes, and exclusion of previously possible stale accepted terms from single and batch Finance reads.

Verification uses the actual signing date for the existing Finance fixture and retains its future move-in and term start. This lets the fixture pass the signed-date guard while exercising the Finance boundary.

Validation passed for 148 Lease and Finance tests. Ruff lint and format checks passed on all changed Python files.

## E2 implementation checkpoint

**Record early move-out** accepts the actual first vacant day for an executed lease before an accepted agreement exists. It closes the lease-owned occupied period and records vacancy on the existing Portfolio timeline. The immutable command receipt retains the early date and the original response. The signed lease, its contractual end and rent terms, and existing Finance records are preserved. Both Lease and Space revisions are checked in the same transaction.

The Lease detail displays the recorded date and an unresolved termination action. A future accepted agreement can drive Finance review through the existing responsibility-date contract. Completing it reuses the recorded vacancy. A fixed lease can also end normally at contractual expiry without cutting rental responsibility back to the early vacancy. A lease with no fixed end still requires a recorded agreement to close through this early-move-out path. Re-letting stays subject to the original lease's resolution and the existing occupancy checks.

This slice uses the existing command and occupancy stores. Regression coverage includes stale Space revision rollback, duplicate and original-result replay, termination after early move-out, normal expiry, restore-history validation, and rent preview equality across the operator submission.

Validated with 150 focused Lease and Finance tests, three packaged Chromium checks, and a separate complete schema validation after early move-out and termination. Ruff, frontend lint and formatting, type checking, and contract validation passed.

## E3 checkpoint. Accepted agreement changes

An operator with workspace write access can propose a replacement while the current accepted version stays effective. Acceptance switches the effective version atomically. The previous version and its original acceptance date stay in history. An operator can record a rescission with a reason. Rescission withdraws the effective agreement, preserves its dates in history, and restores the lease's ordinary Finance rules. Lease detail shows affected rent periods and scheduled checks for review. These changes precede completion and leave physical occupancy untouched.

## E4 checkpoint. Date and occupancy review

The operator sees the rental-local day, the last contractual day, any recorded vacancy, and the accepted agreement dates. The actual first vacant day starts blank except when confirming a previously recorded vacancy. The application rejects future acceptance and actual departure dates. The workflow explains occupancy blockers and links to the successor or rental record. An actual exit that differs from the expected date stays explicit when the operator confirms completion.

## E5 checkpoint. Move-out correction

An operator supplies the corrected first vacant day, a reason, and confirmation. Lease and Space revisions guard the change. The occupied period, adjacent vacancy, and any completed case date update together, preserving the contract and accepted agreement. The audit retains the original date and the reason. Later occupancy, finalized move-out inspections, or unreconciled Finance records prevent the correction.

## E6 and E7 checkpoint. Exit follow-through

The exit shows inspection progress, rent responsibility and coverage, affected rent periods, scheduled checks, and deposit status. One lease-scoped Finance query replaces the per-term coverage and deposit requests on the completed exit view. Finance computes aggregate coverage in SQLite and caps previews at 20 periods and 20 checks, with the full totals and links to the underlying Finance lists.

## E8 checkpoint. Validation

The focused Lease and Finance run passed 153 tests. The refreshed encrypted backup tests passed for a retained replacement proposal and a corrected move-out with its original receipt. Eight packaged Chromium tests passed across early move-out, normal ending, acceptance and rescission, correction, stale or invalid inputs, receipt replay, and the Finance handoff. Ruff, frontend lint and formatting, type checking, and generated contract reproducibility passed.

The [early termination follow-up](early-termination-workflow-follow-up.md) tracks additional gaps found after this delivery, with separate verification results.
