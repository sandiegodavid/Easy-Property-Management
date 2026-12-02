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
| P2 | 3.1 Complete the interaction checklist | Demo A workflows verified | The six remaining workflows and two checklist discrepancies passed. Demo A enforces the Free Pilot AI restriction. Full hosted AI testing requires a deployment where AI transport is enabled. [Checklist results](../ui/live-interaction-test-results-2026-12-02-home-latency.md#manual-checklist-matrix) |
| P3 | 3.2 Align the legacy local Home assertions with the current UI | Complete | Replace retired Home summary and scope selectors with current controls while preserving assertions on scope retention, unavailable data, and dashboard layout. |
| P3 | 3.3 Update adjacent Property and Owners navigation assertions | Complete | Verify Documents after the current occupancy tab list and verify owner search through its current accessible label. |
| P3 | 4.1 Align provisioning and release seed coverage | Verified in the deployed image | The CLI and provisioner use the same seed workflow. A new workspace seeded and replayed using the exact Demo A image demonstrates all four previously omitted finance and owner workflows and evidence attachments. [Checkpoint](#demo-seed-parity-and-interaction-checklist-checkpoint) |
| P2 | 4.2 Audit intermittent authenticated reporting 503 | Verified on Demo A | Trace the initial SMOKE-04 error to its authorization transition. Verify the reporting route across the signed observation deadline, with successful renewed authority and fail-closed behavior when the authority is unavailable. |
| P2 | 4.3 Preserve Home collection scope | Verified on Demo A | After choosing a 30- or 90-day horizon and a reporting period, every Home collection link preserves the effective query and browser Back restores it. Cover both early attention data and a fully loaded dashboard. |
| P3 | 4.4 Reconcile Home manual refresh | Verified on Demo A | Confirm the manual refresh contract against the owning design. Align Home and H-02 and verify in-flight loading and input retention if the action is required. |
| P3 | 4.5 Make the standalone seed verifier calendar-aware | Verified locally | A fresh same-day CLI seed verifies on the first and second days of the month across the supported property time zones. Verify the available timing state without lowering coverage for late and missed items. |
| P3 | 4.6 Investigate the observed Lease directory HTTP 422 | Reproducible path fixed on Demo A | Empty URL filters are omitted from the directory request, and Leasing to Rent works with HTTP 200. Invalid API inputs still return validation errors. The original incident's query was unavailable. [Checkpoint](#lease-directory-and-release-findings-checkpoint) |
| P3 | 4.7 Preserve the archive-filter test with canary history | Verified on Demo A | Verify seeded active properties stay out of the archived view, a no-match query renders the empty state, and clearing filters restores 14 active properties. [Checkpoint](#demo-seed-parity-and-interaction-checklist-checkpoint) |
| P2 | 4.8 Investigate intermittent Providers navigation timeouts | Open | Correlate authenticated HTML navigation with client, edge and Operator timing on recurrence. Record HTTP status or browser transport error, UTC time, endpoint and timing. Provider-detail and category-catalog tests complete without a transport retry. [Checkpoint](#lease-directory-and-release-findings-checkpoint) |
| P3 | 4.9 Align owner-paid seed expense dates with effective ownership | Verified on Demo A | Seed a fresh isolated workspace during Pacific/Eastern calendar skew. Owner-paid expenses post under their property’s effective ownership on the recorded paid date. Repeat the verifier in both clock windows. [Checkpoint](#owner-paid-expense-and-prepaid-check-seed-checkpoint) |
| P2 | 5.1 Review stale task edits and reconcile three checklist cases | Verified on Demo A | A second tab keeps its proposed task edit, reads the first tab’s committed values, and commits only after explicit review. Home keyboard links and Availability help match the checklist. Expense category changes require a reason and retain refund reporting parity. [Checkpoint](#task-conflict-and-checklist-checkpoint) |
| P2 | 5.2 Keep Home running during background session verification | Verified on Demo A | A delayed refresh of the same session preserves mounted reads and existing input. Expired or unverified sessions still restrict access. [Checkpoint](#home-session-and-maintenance-pagination-checkpoint) |
| P2 | 5.3 Apply Maintenance status filters before paging | Verified on Demo A | The active directory filters for Open and In progress before calculating the page and cursor. Matching issues remain visible across pages. [Checkpoint](#home-session-and-maintenance-pagination-checkpoint) |
| P2 | 6.1 Reduce full Home read latency | Verified on Demo A | Reuse the Coverage audit marker calculation within the read and keep the full request ahead of fallback attention. Preserve source totals, ordering, cursor behavior, and independent attention recovery. [Checkpoint](#home-latency-and-money-checklist-checkpoint) |
| P3 | 6.2 Reconcile the two Money checklist cases | Verified on Demo A | Verify recorded receipts through void and replacement history. Expose Owner-reported rent evidence and linked receipt filters and combine them with status and dates. [Checkpoint](#home-latency-and-money-checklist-checkpoint) |
| P2 | 7.1 Keep Home collection links available during summary loading | Verified on Demo A | Both collection links render before the full read, preserve the selected scope, and appear within five seconds in a fresh signed-in Demo A navigation. [Checkpoint](#home-readiness-and-task-deletion-checkpoint) |
| P3 | 7.2 Stop Task and reminder reads after deletion | Verified on Demo A | The confirmation returns to the Task directory, the browser makes zero reads for the deleted Task and its reminders, and lost-response recovery still reconciles without a duplicate delete. [Checkpoint](#home-readiness-and-task-deletion-checkpoint) |
| P3 | 8.1 Verify quote withdrawal through both assignment states | Complete locally | Withdrawal of an assigned quote returns HTTP 409 with `quote_assigned`, preserves state, and succeeds after ending its assignment. The browser can record a replacement with dates copied from the original. [Checkpoint](#lease-directory-and-release-findings-checkpoint) |
| P3 | 8.2 Verify enabled AI workflows and the Free Pilot boundary | Local coverage and hosted boundary verified | Exercise settings, configured destination and draft review in isolated fixtures. Verify Demo A displays the documented restriction and denies the hosted AI API. [Checkpoint](#lease-directory-and-release-findings-checkpoint) |

## Validation matrix

| Area | Check |
| --- | --- |
| Hosted happy paths | Run unchanged SMOKE-01 through SMOKE-05 against the serving image. Record exact pin, endpoint statuses and final console result. |
| Seed parity and replay | Run the CLI and provisioner on fresh isolated workspaces with the same input date. Compare journal operation labels, lifecycle counts and attachment bytes. Replay the provisioner and check for duplicate rows, integrity and foreign keys. Use property-local boundary dates for the standalone verifier. |
| Checklist follow-up | Verify Home capture scope, tenant directory controls, and full write lifecycles on clearly labeled records. Check finalized histories, archive states, unchanged active counts, recovery and restored preferences. |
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

Demo A is serving the seed-parity image with its existing workspace. The five predeclared smoke checks passed in one serial rerun and the full hosted UI suite passed all 60 checks. The report records the initial reporting HTTP 503, Home checklist findings, and remaining manual coverage.

The archived Properties case now verifies the seeded inventory and an explicitly unmatched search. The prior assumption that all archive history was empty failed after the manual checklist archived its labeled property. The focused case and the final full 60-case rerun passed on the same serving image. The test-only change preserves the existing live release.

### Remaining checklist batches

| Batch | Acceptance criteria |
| --- | --- |
| Portfolio and parties | On labeled synthetic properties, suites, owners, tenants and providers, finish the edit, scheduled occupancy, archive/restore, shared identity and assignment cases. Verify default directory counts after cleanup. |
| Leasing and finance | Finish the outstanding lease, renewals, inspections, rent, expense, settlement, scheduled check and owner-report transitions in the report. Verify the original ledger totals, exact lifecycle history and active record counts after cleanup. |
| Maintenance and work | Finish linked assignment, quote, cost, evidence, journal and conversation lifecycles using dedicated synthetic records. Check task reminder and waiting controls in the browser, and verify zero unfinished forms afterward. |
| Entitlements | Run model connection, redaction, and review-draft interactions on a test plan with those controls enabled. Restore plan-appropriate initial preferences. |


## Home, Reporting, and seed verifier checkpoint

[December 2 release and interaction results](../ui/live-interaction-test-results-2026-12-02-home-reporting.md)

Home collection links preserve the selected filters. An early attention cursor is used only when its horizon and property match the destination. The Refresh button refetches both feeds and retains input, tab, and focus.

Managed business reads now obtain a fresh signed observation when their local authority reaches the revocation deadline. Admission rechecks the local row and restore generation after renewal. Write admission and commit-time fences keep their existing behavior. The signed Reporting regression covers fresh reads, expired observations, and a provider outage.

The standalone verifier now checks Birch’s expected timing against its effective local date, then compares date-dependent filter results with the current ledgers. All fresh CLI operations and the complete verifier passed on December 1 and 2 in controlled clocks. The verifier also passed against an existing seed when East Coast properties entered December 2 before Pacific properties. A fresh seed during that split exposed a separate owner expense date issue, tracked in the report.

Ten Home browser tests, 31 hosted access tests, all five local container smoke checks, Ruff, frontend lint, formatting, typechecking, and production builds passed.

The release is active on Demo A. All five live smoke checks and all 60 automated UI checks passed. The first authenticated Reporting request after the signed deadline returned HTTP 200 and advanced the deadline for the same session. The live Home check verified all five collection links and browser Back at both 30 and 90 days, and verified the keyboard focus and in-flight state of the Refresh control. Use the linked matrix for the remaining manual case status.


## Owner-paid expense and prepaid check seed checkpoint

[December 2 seed release and outstanding checklist](../ui/live-interaction-test-results-2026-12-02-expense-seed.md)

The client-owner expense now records the property’s business date. The split-date integration run also exposed a subsequent office prepaid-check collision with the seeded bank transfer. The check and its deposit now use a date strictly before that transfer date. The dataset, journal identities, and recorded expense payer are unchanged.

A fresh seed, full replay, and standalone verifier passed at four controlled instants. At the original December 1/2 split the owner-paid expense posted December 2, and at the New Year split it posted January 1. Every run retained all 219 operations without duplicates. Ruff and the 19 seed and provisioner tests passed, and all five local container smoke checks passed with the final seed.

Demo A reached readiness on the qualified image with the corrected host seed file and an unchanged dataset hash. The pre-cutover off-host point was verified. Both serial live runs passed all five smoke checks and all 60 automated UI tests. The release report has the manual retest evidence and cleanup results.

The manual pass closed 13 of the 49 previously partial cases. Thirty-three remain partial and three have confirmed checklist mismatches. The Free Pilot AI restriction remains recorded separately. Cleanup verified zero unfinished forms and restored the active counts to 14 properties, 12 tenants, and 20 providers.

### Checklist discrepancies from the seed release

The [task conflict and checklist checkpoint](#task-conflict-and-checklist-checkpoint) supersedes the status of the three mismatches and the task conflict in this historical list.

| Priority | Case | Acceptance criteria |
| --- | --- | --- |
| P3 | H-03 Home work queue | Reconcile the documented expandable Home cards with the current direct-link presentation. Verify the supported keyboard actions and return navigation. |
| P3 | P-01 Portfolio leasing-status help | Align the checklist and product decision for the absent leasing-status popover. Keep the verified filters and summary links. |
| P3 | P2-MN-03 Expense context | Align the documented edit scope with the notes-only editor, or restore the required context controls. The exact refund and refund-void reporting delta is already verified. |
| P3 | M-06 Owner-report filters | Resolve whether evidence and receipt filters are required in the directory, then verify the chosen controls with an isolated owner report. |
| P3 | P2-OF-01 Office suite navigation | Update the expected Occupancy & availability tab label, then finish suite classification and the Owner concerns filter handoff. |
| P2 | P2-CF-01 Task draft and record revisions | Verify that both tabs retain their edits when they contend for the same draft, then reach the stale-record review and check that only the accepted revision persists. |
| P2 | Remaining financial and leasing workflows | Use labeled, isolated fixtures to verify posting, replacement, reversal, and retained history against the [open case list](../ui/live-interaction-test-results-2026-12-02-expense-seed.md#remaining-workflow-verification). |
| P3 | Directory pagination and former ownership | Verify the next and first page controls with fixtures above the directory limits. Retain at least two former ownership periods on a synthetic property so the history panel and former card link can be checked together. |

## Task conflict and checklist checkpoint

Task autosave distinguishes a changed source from a shared draft revision conflict. The review panel displays the latest task title, description and priority and retains the stale tab’s proposed edits for explicit confirmation. The real two-tab regression verifies that the first edit remains authoritative until a reviewed save succeeds.

Preparing a submission from an already autosaved draft performs the same source-revision check. [Release and manual verification](../ui/live-interaction-test-results-2026-12-02-task-conflict.md) records the live gate and remaining cases.

H-03 follows the current Home record links and tests keyboard activation and return context. P-01 follows the current Availability filter and keyboard help. P2-MN-03 exercises the restored expense category correction, required reason, notes, and refund reporting parity.

The final image `pilot0-20261202-20f97379-task-conflict-r2` served Demo A after off-host verification point `cbf326c1-5623-47fa-9556-702976f61cb4`. SMOKE-01 through SMOKE-05 passed. The live browser verified stale autosave and stale submission independently and completed H-03, P-01, and P2-MN-03.

The complete UI rerun passed all 60 cases. The manual pass closed 21 of 36 previously open cases and leaves 15 in the linked matrix. Final cleanup found zero unfinished forms and 14 active properties, 12 active tenants, and 20 active providers. The report preserves the earlier Home sign-in interruption and the Maintenance pagination finding.

| Priority | Remaining batch | Acceptance criteria |
| --- | --- | --- |
| P2 | Intermittent Home sign-in interruption | Correlate hosted session and Home full-read timing with the browser entering the temporary sign-in screen. Verify collections and Inventory across ordinary navigation and the signed observation boundary. |
| P2 | Finance and lease lifecycles | Use a newly signed future lease, exercise each outstanding write and reversal, and verify archived or voided accounting and lease history. Removing a synthetic lease requires a separate check for visible rent expectations. |
| P2 | Maintenance directory pagination | Apply multi-status filtering before pagination or otherwise guarantee that a sparse page with a continuation is distinguishable from an empty result. Test retained resolved and cancelled history on the same fixture. |
| P3 | Local time and retained-source workflows | Cover the DST-skipped task deadline, intake provenance, and terminal state in the browser. Verify all generated drafts are cleaned up. |
| P3 | Remaining Providers and Portfolio controls | Verify archive, restoration and documented filters on isolated fixtures with enough rows to expose Next. Capture category assignment and suite classification submit results before declaring those rows complete. |

## Home session and Maintenance pagination checkpoint

The hosted browser refreshes expiring access observations while the same session remains valid. The application keeps the workspace mounted and pauses mutations until verification returns. The API still authorizes every request.

The Maintenance directory sends the selected statuses to the API, which filters the candidate rows before calculating the cursor. The original single-status query remains supported.

The seven hosted browser component tests and the multi-status API regression passed. The extended Maintenance run passed 31 of 32, with the same quote-and-assignment HTTP 409 reproduced independently on the baseline. Ruff, frontend lint, formatting, type checking and the production build passed.

The deployed image `pilot0-20261202-6569d8dd-home-session` reached readiness after verification of off-host point `dbf60791-c320-45a5-bcc1-dc2802cfc822`. SMOKE-01 through SMOKE-05 passed. The live active Maintenance request returned nine matching issues on one page. A two-row request returned the next matching page without duplicates. [Release results and remaining cases](../ui/live-interaction-test-results-2026-12-02-home-session.md)

The final full UI run passed all 60 cases. The manual pass closed 7 of the 15 outstanding cases and documented eight remaining cases. Cleanup verified zero unfinished test forms, zero draft leases, and the baseline of 14 active properties, 12 active tenants, and 20 active providers.

| Priority | Follow-up | Acceptance criteria |
| --- | --- | --- |
| P2 | Home full-read latency | Measure the full Home read alongside session and attention timings. Keep the mounted workspace recoverable and deliver both collection links within the original five-second test budget. |
| P3 | Quote withdrawal contract | Completed in the [release findings checkpoint](#lease-directory-and-release-findings-checkpoint). The regression verifies HTTP 409 for an assigned quote and successful withdrawal after ending the assignment. |
| P3 | Owner report and receipt checklist discrepancies | Reconcile evidence and receipt filters with the Owner reports UI. Confirm the intended receipt correction workflow and verify the resulting history through the browser. |
| P2 | Deposit, owner-report and work lifecycles | Finish the hosted deposit funding and settlement, owner-report receipt creation and adoption, and linked task and conversation checks using isolated fixtures. Verify terminal state and financial parity. |
| P3 | Inspection chronology | Use a date-controlled test workspace to execute a lease, finalize an inspection, advance the property business date and complete move-out. Verify correction lineage, condition comparison and the absence of automatic deductions. |

| Validation area | Result |
| --- | --- |
| Background and hard expiry | A delayed same-session refresh allowed a protected read and preserved the editor. Existing hard-expiry, device revocation and explicit continuation checks passed. The live Home collection links opened without sign-in interruption. |
| Maintenance invalid inputs and cursor | The API rejected an unknown status with HTTP 422. Active status filtering produced a full first page and a distinct second page at a two-item limit, while cancelled history remained available separately. |
| Deployment and cleanup | The verified recovery point preceded the container replacement. The seed qualified through replay, all five live canaries passed, and test fixture cleanup restored baseline active counts. |

## Home latency and Money checklist checkpoint

Coverage queries share materialized accounting audit markers between the rent and deposit joins. The coverage projection is materialized before downstream classification. Home lets the full read start before the fallback attention read and keeps disabled reads from issuing focus-triggered requests. Scope, capture, and continuation contracts stay supported.

Release `pilot0-20261202-211f7ad5-home-latency` passed the five live smoke checks and all 60 live UI tests after verified backup `1b9da8b9-4621-4f4d-81fa-f242f5022822`. In eight serial samples per release, median hosted Home API duration fell from 2.04 seconds to 1.16 seconds. The latest sample’s slowest calendar-link readiness was 1.86 seconds. [Release and checklist evidence](../ui/live-interaction-test-results-2026-12-02-home-latency.md)

M-02 now follows the supported void-and-replace receipt flow. M-06 can filter supporting evidence and active or voided linked receipts through the existing Owner accounting API.

Both Money checklist cases and all six remaining workflows passed. Inspection evidence was verified on Demo A. The finalized correction and move-out comparison were verified in a date-controlled workspace using the same packaged release. Cleanup reached zero unfinished forms and 14 active properties, 12 active tenants, and 20 active providers.

| Priority | Follow-up | Acceptance criteria |
| --- | --- | --- |
| P2 | Home readiness timing tail | Measure fresh Home navigations with browser and request timings. Both collection links consistently appear within five seconds on Demo A. |
| P3 | Task reads after deletion | Successfully deleting a Task closes the detail and stops further Task and reminder requests for that record. |

| Validation area | Check |
| --- | --- |
| Home exact reads | Exercise mixed source composition, capture equality, continuation, storage query budgets, rollback, restored snapshots, and the full response on the existing synthetic database. Compare serial browser samples before and after cutover. |
| Money directory | Verify no evidence versus evidence, active versus voided linked receipts, and combined filters through the browser. Invalid query values remain API-validated. |
| Hosted and manual | Pass all five serial smoke checks, run the full UI suite, and retest the six open workflow cases with labeled fixtures and cleanup evidence. |

## Home readiness and Task deletion checkpoint

Home renders the Calendar and appointments and Information review links while the summary loads. The links preserve the selected property, horizon and reporting dates. A successful full read adds the matching totals and compatible capture cursor. The full Home read takes fetch priority over background change polling and the maintenance banner, and visibility refresh uses one mechanism.

A committed Task deletion removes its detail and reminder queries from the workspace cache before refreshing directories. The completion screen returns to the Task directory. The saved receipt still reconciles a lost delete response without issuing another delete.

The four focused browser checks and all five local and live smoke checks passed. Demo A reached readiness on `pilot0-20261202-598a739c-home-ready-r3` after verification of recovery point `4921aa45-a196-4a50-a605-2dde4636d4a9`. The slowest of 12 fresh navigations showed both Home collection links within 1.102 seconds. The live Task deletion returned to the directory with zero browser requests for the deleted Task and its reminders.

All 60 live UI cases passed on the same image after the deposit test was scoped to the nine named seed records. Retained synthetic deposit history had caused the original total-count assertion to fail. Cleanup left zero unfinished forms and preserved the active baseline of 14 properties, 12 tenants, and 20 providers. The [release findings and test matrices](../ui/live-interaction-test-results-2026-12-02-home-ready.md) record the full set of checks and earlier open items.

| Validation area | Check |
| --- | --- |
| Home access and read budget | Hold the full response, verify scoped collection navigation, and time 12 serial fresh signed-in navigations on each pin. Capture the full GET independently. |
| Task deletion and retry | Load the detail and reminders, commit deletion, and watch both request paths through completion and the return to the directory. Reconcile a lost delete response with one write. |
| Deployment and persistence | Verify the off-host recovery point before cutover, qualify replay of the current seed, pass all five local and live smoke checks, and run all live UI cases on the serving pin. Verify zero unfinished forms and unchanged active counts. |

## Lease directory and release findings checkpoint

Valueless Leasing filters now resolve to the same directory query as omitted values. The browser regression opens a URL with empty filters, verifies the unfiltered directory response, opens the seeded Willow House lease and follows View rent. The deployed baseline sent all five empty values and returned HTTP 422. The original report had captured the endpoint and status only.

The quote regression now opens the schedule disclosure, follows the current confirmation labels, verifies the assignment guard and checks successful withdrawal and replacement after ending the assignment. Four local AI browser cases and 88 focused Python cases passed across AI governance, Lease directory and quote withdrawal. Demo A's hosted AI policy remains in effect.

Demo A reached readiness on `pilot0-20261202-5f9fa5d9-release-findings` after verification of off-host point `b0f01292-03e3-45f3-a0a0-b508ce0535bf`. All five live smoke checks and all 60 full UI cases passed. The previously failing empty-filter URL returned HTTP 200 and the invalid-status API control returned HTTP 422. The AI settings page displayed the Free Pilot notice and the API returned the expected HTTP 403.

Both Providers workflows passed in all 16 rounds on each release. The archived transport timeout remains open. All 30 extended Home samples showed both links within 886 ms. One full Home request took 3,107 ms, so the full-read timing remains a separate observation. Final cleanup verified zero unfinished forms and the baseline active counts of 14 properties, 12 tenants, and 20 providers.

The [release verification report](../ui/live-interaction-test-results-2026-12-02-release-findings.md) records the remaining transport investigation, release gates and final cleanup.

| Validation area | Check |
| --- | --- |
| Leasing to Rent and invalid input | Compare the empty-filter URL on the old and updated pin, open a seeded lease and its Rent view, and verify that an invalid API status still returns HTTP 422. |
| Quote state and retry | Confirm the server conflict preserves the assignment and quote. End the assignment, withdraw the quote, and verify the replacement's predecessor and dates. |
| Providers transport | Review archived Chromium traces and matching GCP records. Exercise the two reported Provider flows in 16 serial samples per release without retries. |
| Hosted policy and timing | Check the AI route's Free Pilot restriction and API denial. Measure 30 fresh Home navigations and run all live smoke and UI cases on the exact qualified pin. |

## Cohort promotion preflight

Demo A passed all five live smoke checks. The exact candidate rejected the active Demo C and WWJDF business database copies at `operator_recovery_records`, where the existing form-key `CHECK` lacks `lease.correct_start_date`. Both copies validated under their serving image. The candidate validated their access and recovery stores. [Preflight results](../ui/live-interaction-test-results-2026-12-02-cohort-preflight.md)

| Priority | Follow-up | Acceptance criteria |
| --- | --- | --- |
| P1 | Qualify data-preserving cohort compatibility | Match the recognized source constraint and validate the target shape on isolated copies. Preserve recovery records, unfinished forms, audit history and foreign keys. Prove interrupted and repeated execution and a compatible rollback path before the next maintenance window. |
| P1 | Reconcile Admin and serving pins | Run the [cohort rollout](../hosting/operations/pilot0-release-rollout.md#3-canary-and-cohort-rollout) with fresh verified recovery points. Verify all three live pins and five smoke checks before recording observed releases and withdrawing obsolete admission choices. |
| P2 | Remove retired artifacts | Inventory references after rollout. Verify that running and selected image IDs remain present. Reclaim unused local copies and apply reference-safe off-host pruning to eligible points. |

The [schema upgrade workflow](../hosting/research/SQLITE_SCHEMA_UPGRADE_WORKFLOW_2026-10-31.md#8-release-qualification-matrix) defines the qualification matrix for any approved compatibility work.

### Approved migration slice

Prepare the replacement on a SQLite snapshot while the Operator is isolated from writes. Admit only the exact old and new form-key constraints. Rebuild the recovery record table in a transaction, preserve its rows and row IDs, recreate its indexes and compare all logical data and other schema objects. Open the copy using the exact candidate image before publication. Retain the original and its compatible image behind the maintenance fence until candidate readiness. Restore the original before admitting any writes if the gate fails.

Verify source rejection, rollback on a failed rebuild, repeat execution, foreign keys, integrity and exact data parity on isolated copies of Demo C and WWJDF. Before publication, require an off-host point captured and verified for the drained source. After both activations and their canary gates, reconcile Admin and remove only unreferenced artifacts and recovery objects.

The [cohort rollout results](../ui/live-interaction-test-results-2026-12-02-cohort-rollout.md) record the migration, per-activation smoke checks, Admin reconciliation and cleanup.

Completed the migration on Demo C and WWJDF with verified pre- and post-migration recovery points. Both activations returned HTTP 200 and both five-check smoke gates passed. The three Operator runtime and Admin catalog pins match. Local cleanup recovered about 9 GB. Off-host cleanup pruned 20 historical recovery points and verified the newest point for each workspace and Admin control.
