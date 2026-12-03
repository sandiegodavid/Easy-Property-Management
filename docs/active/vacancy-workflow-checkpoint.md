# Vacancy workflow checkpoint

December 5, 2026 · Implementation and validation of the [vacancy workflow follow-up](vacancy-workflow-follow-up.md). The [original audit](../ui/vacancy-workflow-test-results-2026-12-05.md) records behavior before these changes.

## Delivered

| Batch | Outcome |
| --- | --- |
| Classification and schedules | **Set occupancy** opens today's initial classification with occupancy ready to edit. Both availability write paths reject a newly entered past leasing date. The schedule editor starts with the existing date, status and note. Only the latest eligible manual schedule exposes editing and cancellation. Current corrections retain their original date, and conflicting records lead to source review. |
| Discovery and records | Home lists upcoming vacancies separately and shows leasing status beside current occupancy. Exact rental links scroll and focus the selected heading and restore focus on return. Properties requires the same rental to match both status filters and identifies matching rentals on each card. Units exposes occupancy history and retained reasons through the audit history. Property status refreshes while visible when a transition is pending, and Home continuation pages retain their captured scope. |
| Lease handoff and guidance | An open lease with recorded move-out identifies the prerequisite for signing a successor. Units shows the source lease's actual status and links to move-out. A ready rental can continue its draft or go to the Leases tab. Date guidance, contextual Back links, and home, office and suite labels were updated. |

The timeline still has one occupancy transition per rental per day. The workflow preserves the difference between physical vacancy, leasing readiness, and the prior lease's legal lifecycle.

## Validation

The tests and Chromium probe used disposable workspaces.

- The owner-context communication query-plan assertion at `test_context_sources.py:511` also fails on an isolated checkout of the unchanged `a51bc762` baseline. The connection count, statement budget, and communication total assertions pass before it fails. Vacancy-focused reader verification includes the lease context budget test.

- Focused backend tests passed 128 checks covering Portfolio status and query budgets, Home inventory and contracts, and Lease occupancy and release.
- A Chromium probe used a recorded early move-out and a successor draft. Units showed the signed source lease and linked to its move-out. The first signing attempt returned HTTP 409 with the prior-lease prerequisite. After the prior lease ended, Units showed the ended source and the same successor signed successfully. The probe reported no uncaught page errors.
- All 29 focused Playwright tests passed against the rebuilt wheel assets. The browser matrix covered initial vacancy, past-date feedback and draft preservation, scheduled actions, Home paging and exact-rental focus and return, mixed-suite filtering, archived suites, and lease ending and renewal.
- A separate final run passed 17 focused context and inventory reader tests after the bounded property-preview query adjustment. Ruff lint and format checks, frontend lint and formatting, full frontend type checking, and contract generation checks passed.
