# Lease ending workflow test results

Reviewed December 5, 2026 against the current Lease service, Operator UI, Finance readers, and manual. The [follow-up plan](../active/lease-ending-workflow-follow-up.md) contains the prioritized remediation and validation matrix.

| Branch | Result |
| --- | --- |
| Contract last covered day versus recorded vacancy boundary | Chromium passed the inclusive display and exclusive stored boundary check. |
| Negotiated early termination, documents and proposal detail | Chromium passed the normal accepted-case completion and document/context checks. |
| Continuous renewal with no move-out | Chromium passed. The ledger keeps the original contract and hands off occupancy. |
| Lease lifecycle, stale occupancy, original results, void, and normal/early guards | 52 focused Python cases passed on disposable fixtures. |
| End while a proposal is open, then use a stale acceptance command | Confirmed defect in a disposable service probe. |
| Early physical departure without agreement, rescinded agreement, and correction after recorded move-out | Source reviewed. The service leaves these paths without a matching operator command. The design notes the decisions required before implementation. |
| Final rent, checks, deposit, and inspections as a combined exit | Source reviewed. The individual links exist. This pass did not run all downstream writes or independently verify a complete backup/restore for the exit workflow. |

## Reproduced lifecycle defect

1. On an executed lease, create a termination request and an open proposal. Choose an earlier date for the proposal's rent responsibility than the normal lease boundary.
2. Record normal end at the fixed term's first vacant day. Expected: the open negotiation follows a defined terminal outcome while retaining its history. Actual: it remains `proposed`.
3. Try accepting the proposal after ending, with the current Lease revision. Expected: acceptance is rejected. Actual: it succeeds, even with a future recorded acceptance date in the probe. Finance's responsibility lookup includes accepted terms.
4. Attempt completing the case. Expected: the accepted case can complete or the acceptance could not have been recorded. Actual: the service rejects completion with “Only an executed lease can be ended or terminated.”

Reviewed routes are `/leases/{id}`, `POST /api/leases/{id}/end`, `POST /api/termination-cases/{id}/accept`, and `POST /api/termination-cases/{id}/complete`. The defect was reproduced through service calls, so no HTTP statuses or browser console output were captured. The disposable workspace was cleaned up. Chromium used the packaged test app at ports 18744 and 18745. No customer records or hosted services were used.

## Browser result and review checkpoint

Eight of nine Chromium cases passed, including the ordinary compatibility path for direct termination, void, both selected inspection scenarios, and the accepted-case completion flow. The normal end scenario timed out before submission at `leasing-inspections.spec.ts:1731`. Its locator expects “Actual move out on (required)” while the current UI renders “Move-out / first vacant date (required)” and a lease-end-specific confirmation. Expected: the test uses those controls and verifies a recorded vacancy. There was no end-write HTTP status because the test sent no write. The retained browser trace is in the disposable test output. The normal end write itself passed in the direct SQLite probe. The browser rerun with corrected test selectors and broader end-to-end and restore coverage remain pending at the weekly usage checkpoint.

## Early move-out implementation verification

The packaged Chromium test opened the new action on a signed fixed-term lease, entered the actual first vacant day, confirmed vacancy, and verified that the lease still displayed the unresolved termination. The before and after rent previews matched and the relevant HTTP reads returned 200. Normal end replay and the existing accepted-case completion scenario also passed in Chromium. The test servers used disposable local workspaces and exited at completion.

Direct backend regressions verify the Portfolio vacancy period, stale Space revision rejection, replay, agreement completion against the same move-out date, and normal fixed-term expiry. No hosted environment was used.

## Remaining Lease ending improvements verification

| Scenario | Result |
| --- | --- |
| Early vacancy without changes to the rent preview | Passed |
| Accept a replacement agreement and record rescission | Passed |
| Correct an already recorded first vacant day | Passed |
| Normal end, deposit review and retry, and inspection navigation | Passed |
| Reject a move-out date before occupancy start | Passed |
| Replay the original normal-end result | Passed |
| Complete an accepted early termination | Passed |
| Execute the normal end from the leasing lifecycle form | Passed |

The normal end test now uses the visible move-out and confirmation labels. The exit review used the new bounded Finance endpoint, including an injected HTTP 503 and successful retry on the normal end scenario. The replacement and correction scenarios verified the resulting records via the supported Lease APIs. Temporary local test servers exited after the run. The focused Python suite passed 153 tests, with a separate rerun of the two enhanced encrypted backup and restore scenarios passing. No hosted workspace was used.
