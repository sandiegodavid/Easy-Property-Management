# Fresh Demo A release remediation

[Fresh rollout and UI evidence](../ui/live-interaction-test-results-2026-12-01-fresh.md) · [Earlier findings and rollout remediation](DEMO_A_RELEASE_UI_REMEDIATION_2026-12-01.md)

## Batches and acceptance criteria

| Priority | Batch / slice | Status | Acceptance criteria |
| --- | --- | --- | --- |
| P1 | 1.1 Verify a seed-compatible release | Complete | The live Operator uses the exact qualified image. The displaced data and newly seeded workspace each have a verified off-host point. |
| P1 | 1.2 Prevent Cloudflare analytics injection on hosted HTML | Complete on Demo A | Use `no-transform` to keep hosted HTML intact. The four probed routes carry the original script policy and no beacon. |
| P1 | 1.3 Verify the live hosted gate | Complete on serial rerun | Pass SMOKE-01 through SMOKE-05 in a single serial run on Demo A and retain the original observability checks. |
| P2 | 1.4 Handle expiration of the signed revocation observation | Verified on Demo A | At the signed revocation observation deadline, an authenticated read returns HTTP 200 with the same session ID and a later verified deadline. A genuine provider outage still fails closed. |
| P2 | 1.5 Resolve the cutover Settings 503 | Verified on Demo A | After readiness, send authenticated Settings as the first request after the signed observation deadline. Require HTTP 200 and a later verified deadline for the same session. Preserve fail-closed behavior when authority is unavailable. |
| P2 | 2.1 Update acceptance tests for the current UI | Complete | Confirm the intended Home scope copy, reporting period label and Birch late-fee navigation against the owning designs. Assert the supported UI and verify the exact paid Birch assessment through its current route. |
| P2 | 2.2 Make demo checks composable with hosted canary history | Complete | Check signed leases and active issues with explicit lifecycle filters. Separately verify voided and cancelled history. The same UI suite passes both before and after smoke. |
| P2 | 2.3 Align Search shortcut focus with the interaction plan | Verified on Demo A | Ctrl+K and ⌘+K open Search with focus in the query input, or the owning interaction specification records a verified accessible focus sequence for immediate keyboard entry. |
| P2 | 2.4 Verify Home latency and cursor recovery | Verified on Demo A | Home side links appear within the UI test deadline. A write between capture and pagination preserves consistent results, gives a supported refresh path and avoids persistent console errors during the workflow. |
| P2 | 3.1 Complete the interaction checklist | Open | Run remaining applicable rows from the 72-case plan with isolated synthetic records, cleanup and evidence. Verify the Free Pilot AI restriction locally on the plan and test the full AI workflow on a plan that enables it. |
| P3 | 3.2 Align the legacy local Home assertions with the current UI | Complete | Replace retired Home summary and scope selectors with current controls while preserving assertions on scope retention, unavailable data, and dashboard layout. |
| P3 | 3.3 Update adjacent Property and Owners navigation assertions | Complete | Verify Documents after the current occupancy tab list and verify owner search through its current accessible label. |
| P3 | 4.1 Align provisioning and release seed coverage | Open | Use one proven seed workflow or add a parity check. A newly provisioned workspace demonstrates deposit settlements, scheduled checks, owner reports and owner concerns. |

## Validation matrix

| Area | Check |
| --- | --- |
| Hosted happy paths | Run unchanged SMOKE-01 through SMOKE-05 against the serving image. Record exact pin, endpoint statuses and final console result. |
| Invalid inputs | Confirm unauthorized API access returns 401, invalid HTML routes render 404, and invalid edits produce inline validation while preserving input. |
| Retry and rollback | Repeat the mutation smoke suite and verify draft continuity, idempotent commands, archived or voided fixtures, unchanged active counts and zero unfinished test forms. |
| Persistence and schema | Confirm active lease and issue counts remain stable across smoke, historical state remains visible with explicit filters, and the fresh workspace initializes under its existing Demo A binding. |
| Backup and restore | Verify approved off-host points before restart. Validate a restore in isolated staging. |
| Query and console | Keep the existing observability and timing gates. Exercise desktop and 320/390 px routes with no unexpected first-party HTTP errors or uncaught browser errors. |

## Follow-up checkpoint

[Demo A follow-up release and test report](../ui/live-interaction-test-results-2026-12-01-follow-up.md)

The December 1 follow-up updates hosted HTML delivery and the demo browser suite. The Home checks use the current action queue and reporting period. Leasing checks verify the signed portfolio and follow the selected lease into Money for the exact paid assessment. Maintenance assertions scope active counts explicitly, and Back navigation checks the original issue is visible after returning. The demo suite now accepts a target URL and authenticated Playwright state through its configuration.

The pre-deploy check passed all 22 Home, Leasing and Maintenance tests with the previous smoke history present. Ruff, 55 server delivery tests, frontend lint, formatting and type checking passed. The Operator package retained the same schema resources and locked dependencies as the deployed seed release.

The follow-up deployed to Demo A, verified the Cloudflare beacon was absent from the four probed HTML routes, and passed all five unchanged serial smoke checks on rerun. The full UI rerun passed 60 of 60 checks. The follow-up report records the initial run failures and open investigations.

## Session and Home reliability checkpoint

[Release, smoke and UI verification](../ui/live-interaction-test-results-2026-12-01-reliability.md)

The session status read now renews an expired revocation observation through the existing signed identity channel and rechecks local authority. The Home inline pager reports stale capture state without changing the explicit collection cursor contract. Home schedules the full read first and keeps an independent attention fallback. The linked report tracks the signed deadline, stale pagination, cold navigation, and hosted suite evidence.

The reliability release is active on Demo A. Live smoke passed all five checks in one run, and the hosted demo suite passed 60 of 60 tests. See the report for the exact pin, targeted probes and remaining items.

## Home acceptance and Search focus checkpoint

[Release verification and remaining issues](../ui/live-interaction-test-results-2026-12-01-search-focus.md)

All 11 local Home tests passed against the current dashboard. Search now focuses the labeled query input after navigation and refocuses it on repeat keyboard activation without clearing the current query. The hosted smoke asserts focus before typing. The expanded local run passed 19 of 21 tests. The report records two independent stale test expectations in Property and Owners navigation.

The Search focus release was deployed to Demo A. The hosted UI suite passed 60 of 60. The serial smoke suite passed all five checks. The linked report contains the test matrix and remaining findings.

## Settings and local navigation checkpoint

[Release verification and remaining issues](../ui/live-interaction-test-results-2026-12-01-settings.md)

Settings now renews an expired signed observation before admitting the request. The local tests verify the current Property Documents fallback and Owners search behavior. The live report records the smoke and full UI suites and a Settings-first read after the actual observation deadline.

The Settings release is active on Demo A. The full suite passed 60 of 60 checks. The serial smoke suite passed all five checks. The report records the live Settings deadline and local navigation results.

## Demo seed parity and interaction checklist checkpoint

[Seed qualification and interaction results](../ui/live-interaction-test-results-2026-12-01-seed-parity.md)

The local CLI, hosted provisioner, and hosted local-test harness now share one ordered seed plan. Hosted provisioning supports the plan's evidence uploads and preserves its initial seed date for resumption. The hosted provisioning wizard validates the current dataset and matching seed script. The released image passed the complete offline seed and replay in an isolated GCP workspace.
