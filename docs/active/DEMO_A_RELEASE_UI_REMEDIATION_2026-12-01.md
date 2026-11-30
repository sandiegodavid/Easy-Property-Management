# Demo A release qualification and UI remediation

**Status** In progress. Local UI and smoke gates passed. The final Operator image is staged on GCP. Canary authentication and the pre-update backup were verified. The candidate failed startup, and the prior Demo A container was restored. The new-release UI pass is pending a schema-safe candidate.  
[Findings and full interaction matrix](../ui/live-interaction-test-results-2026-12-01.md) · [Smoke gate design](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) · [Pilot 0 rollout runbook](../hosting/operations/pilot0-release-rollout.md)

| Priority | Batch / slice | Acceptance criteria |
| --- | --- | --- |
| P1 | 1.1 Repair smoke selectors (F3), complete | Exercise the actual provider creation control, calendar link, and appointment confirmation checkbox. Preserve functional and console assertions. |
| P1 | 1.2 Prevent paging an outdated Home capture and remove the smoke setup race (F1), complete | Wait for the authoritative current capture before paging. Retain the visible preview and already fetched rows during refresh. Preserve the explicit recovery path when a genuine continuation conflict occurs. The regression case and all five local smoke checks pass. |
| P1 | 1.3 Prepare hosted activation | Verify an authorized Playwright canary session. Check current image and schema compatibility, and capture and verify a fresh off-host recovery point during the applicable maintenance window before restarting Demo A. |
| P1 | 1.4 Activate and verify Demo A, blocked on F8 | Verify the intended Operator pin and readiness. Immediately run SMOKE-01 through SMOKE-05 with console and HTTP checks active. Follow the documented stop and rollback policy on any failure. |
| P1 | 1.5 Resolve the recoverable form constraint difference (F8), awaiting scope | Qualify a data-preserving rollout path or a release scoped to the existing constraint before attempting another restart. Validate the exact image on a representative retained workspace first. |
| P2 | 2.1 Remove public analytics script policy error (F2) | A clean browser loads Demo A without a CSP error for the injected analytics beacon. Preserve the application script policy. Verify ingress behavior in anonymous and signed-in contexts. |
| P2 | 2.2 Repair maintenance fixtures (F4), complete | Wire the real Party operations dependency into the isolated Portfolio fixture. The four attribution, quote, and restore tests reach their workflow assertions. |
| P2 | 2.3 Repair demo browser failures, complete locally | Correct stale selectors and fixtures, fix the lease tenant picker (F5), and pass all 60 read-only local candidate checks. |
| P2 | 2.4 Run the full hosted interaction plan, pending activation | Complete the 72-case interactive matrix on the newly activated release and verify cleanup. |
| P2 | 2.5 Follow up on the Task tenant picker (F6), open | Load the roster within the API limit and preserve search for larger rosters. Verify no HTTP 422 on the supported Task workflow. |
| P2 | 2.6 Make the demo verifier date-aware (F7), open | A first-of-month fixture validates the unpaid due expectation and verifies lateness when the calendar makes it applicable. |
| P3 | 3.1 Improve release ergonomics | Document a supported manually authenticated Playwright session flow, run preflight before staging the build, keep sanitized failure evidence, and make local test container names and ports project-specific. Investigate route-level bundle splitting using measured load time. |

## Validation matrix

| Area | Check |
| --- | --- |
| Happy paths | A current Home capture pages successfully. All five local and live smoke cases pass. Run Phase 1 and Phase 2 only on the new live pin. |
| Invalid combinations | Invalid routes render the HTML fallback. Invalid form and payment data show structured feedback. A true changed-source cursor continues to return a conflict with the existing retry affordance. |
| Idempotency and retry | Pause paging while refreshing. No auto-retry loop on a genuine stale-cursor response. Verify safe draft resume and repeated synthetic command handling. |
| Rollback and cleanup | Cancel or archive synthetic records per the plan. Verify zero unfinished forms and baseline counts. Preserve stored writes if reverting to the previous compatible image. |
| Persistence and schema | Match candidate schema files with the previous pin. Validate readiness and reload affected records after save. |
| Backup and restore | Verify a fresh off-host point before any restart. Exercise the maintenance attribution restore test on the local fixture. |
| Query bounds | Preserve Home continuation page limits and verify no continuation requests are made with a displayed fallback while the live read is pending. |

## Checkpoint

[December 1 release evidence and test matrix](../ui/live-interaction-test-results-2026-12-01.md) records source state, image digests, the baseline observations, and the remaining live work.
