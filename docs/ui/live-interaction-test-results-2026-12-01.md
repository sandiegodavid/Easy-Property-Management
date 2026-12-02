# Demo A release and UI test results

**Date** 2026-12-01 (Pacific)  
**Target** https://demo-a.epmdemo.xyz/  
**Status** The candidate was activated and then rolled back after failing startup. Demo A is healthy on the previous pin. The new-release UI pass is blocked.  
[Interaction test plan](interaction-test-plan.md) · [Prioritized remediation plan](../active/DEMO_A_RELEASE_UI_REMEDIATION_2026-12-01.md)

## Release checkpoint

The initial candidate was `pilot0-20261201-90afa3fc-worktree`, based on `90afa3fc` plus six pre-existing changes for the expense-to-maintenance link and API contract. Those changes and the three initial smoke selectors are now in `5f11fd1b`. The replacement Operator, `pilot0-20261201-5f11fd1b-home-fix`, also contains the Home pagination fix. Both Linux AMD64 candidates and the Admin build were built offline on GCP VM `epm-h02-host` using its pinned dependency lock. Both archive checksums verified before extraction. The final Operator, `pilot0-20261201-5f11fd1b-ui-qa`, also fixes the lease tenant picker. The proposed activation scope is Demo A.

| Artifact | SHA-256 |
| --- | --- |
| Final Operator | `4d46d03ea092195101350b97e0a623c97ee0926db80560883d033b999b3c6a61` |
| Final Operator context | `2a8bd1246d59620ac781cb601d82c8ebc6a2fa68d86f85034bef95671bef1faf` |
| Replacement Operator | `55ccfa3a1fdcbf56c0218d1ee3b66cd0a34d6d2379c14ba8ee9e66ffabe10936` |
| Replacement Operator context | `95ef940c4fc59b67ef708cdf667733d0013866cacebaed9e51e4961d595b6b53` |
| Initial staged Operator | `0c9dfed1b08384372590e42d715179672ed04580fc7cb89ca41c16045da4f103` |
| Staged Admin | `0f0b4a40037e28c7097b3ea74ce3882d37f4357a818d82b3598f607a253bd62e` |
| Uploaded contexts | `5e9894f86cc8c624be21f292c87073e6449361706b7cf30ea31c8adada61fc11` |
| Running Demo A Operator | `819a5ac22ae76e4d9ab44e3a5fe8f5c2d57a70f7040b6a35c81f82015cc4a2f6` |

Packaged Operator schema file checksums matched the running image. Docker reported Demo A healthy, and its internal `GET /health/ready` returned HTTP 200. The backup runner dry-run reported `clean:unchanged`. The first backup preflight was read-only. After canary authentication, the supported forced backup runner quiesced Demo A, reported unchanged protection, and brought the same image back to healthy. Its output kept the older November 29 capture and verification timestamps. The user then approved a single synthetic checkpoint task. Creation returned HTTP 201 and cancellation returned HTTP 200. The cancelled task is retained in history as `[RELEASE-BACKUP-20261201] Synthetic checkpoint fixture`. The next forced run produced point `a4622eb1-9329-4c94-8467-19a5a683f3da` at 16:03:57 PST, verified it off-host at 16:04:09 PST, and returned healthy protection with no dirty state. Admin was left in place. The prior Operator pin was restored after the startup failure. The user confirmed the maintenance window was active. GCP preflight reported no host maintenance notice file and all five queried hosting services active. Final inspection confirmed the previous Demo A image still healthy and the staged final image schema resources identical.

| Pre-release validation | Outcome |
| --- | --- |
| Operator, Admin and Central builds | Passed. OpenAPI and TypeScript contracts reproduced. |
| Python lint and format | Passed on all four Python files changed across the release and fixture repair. |
| Frontend lint, formatting and type check | Passed after formatting the smoke test edits. |
| Maintenance Python suite | 79 passed after repairing the fixture. Four initial failures also reproduced at committed `90afa3fc`. |
| Focused Home browser suite | 3 passed, including fresh pagination and rejected continuation recovery. |
| Fresh local browser suite | 60 passed, with all 17 follow-up failures resolved locally. See the run history below. |
| GCP post-deploy canary | The user signed in to a dedicated temporary Chrome profile. The locally saved Demo A Playwright state had mode `0600` and returned HTTP 200 from authenticated settings. The candidate never became ready, so live smoke on that pin did not start. The prior pin reached readiness after rollback. Its public smoke recheck blocked on the pre-existing Cloudflare analytics console error. |

## Official smoke gate on the local candidate

The corrected suite passed all five checks twice on the Home fix and again on the final local candidate with the lease picker fix. The table includes the initial failure evidence. A parallel diagnostic rerun hit shared Playwright artifact cleanup. The two final passes used an isolated result directory.

| Check | Result | Evidence |
| --- | --- | --- |
| SMOKE-01 | Pass | Hosted boundary, session/settings and HTML fallback. |
| SMOKE-02 | Pass | Home, search, overview read checks and provider entry passed after correcting the stale label. |
| SMOKE-03 | Pass | Draft recovery, tenant CRUD and lease cleanup. |
| SMOKE-04 | Pass | Finance, reporting, and logical storage assertions. |
| SMOKE-05 | Pass on both final runs | Initially failed when the console gate caught a Home items HTTP 409 during setup. Final runs verified the calendar and saved the appointment outcome with clean console and HTTP checks. |

## Full hosted interaction matrix

All 72 Phase 1 and Phase 2 scenarios are blocked **on the new release** because the candidate failed readiness and was rolled back. The old-release entries below describe short preflight observations only. Preflight stopped when the user specified full testing only on the new release.

| ID | Scenario | New release on Demo A | Old release preflight |
| --- | --- | --- | --- |
| G-01 | Landing & Redirect | Blocked | Pass. Signed-in landing opened Home with December defaults and all nine destinations. |
| G-02 | Keyboard Shortcut & Search | Blocked | Partial. One-character prompt, Alder search, archived toggle, and result navigation exercised. Keyboard shortcut and search return not checked. |
| G-03 | Unfinished Forms / Draft Recovery | Blocked | Not run |
| G-04 | Theme Persistence | Blocked | Not run |
| G-05 | Responsive Narrow Nav & Overflow | Blocked | Not run |
| G-06 | Invalid Route Fallback | Blocked | Pass. Both invalid URLs showed Page unavailable and Return Home. Return Home navigated to Home. |
| H-01 | Filters & URL Sync | Blocked | Partial. Filters panel displayed property, horizon and date fields. Filter mutations and URL synchronization not checked. |
| H-02 | Manual Refresh | Blocked | Not run |
| H-03 | Work Queue Sub-tabs & Expandable Cards | Blocked | Partial. Waiting and Upcoming panel switches verified. Item expansion and actions not checked. |
| H-04 | Full Collection Drill-downs | Blocked | Partial. Needs action, Calendar and appointments, and Information review drill-downs opened. Waiting and Upcoming drill-downs not opened. |
| H-05 | Recorded Money & Inventory Links | Blocked | Partial. Rent received opened Money and vacant units opened Inventory. Money parity and retained filter values not checked. |
| P-01 | Portfolio Filters & Quick Links | Blocked | Not run |
| P-02 | Create Property (Validation + Happy Path) | Blocked | Not run |
| P-03 | Property Detail Sub-tabs (all 8) | Blocked | Not run |
| P-04 | Units / Spaces CRUD | Blocked | Not run |
| P-05 | Property Setup Edit, Ownership & Archive/Restore | Blocked | Not run |
| P-06 | Information Review / Coverage Flow | Blocked | Not run |
| O-01 | Directory Filters & Links | Blocked | Not run |
| O-02 | Owner Detail Sub-tabs (all 7) | Blocked | Not run |
| O-03 | Owner Edit & Contact/Identity Lifecycle | Blocked | Not run |
| T-01 | Search vs Browse Mode | Blocked | Not run |
| T-02 | Create Tenant (Validation + Happy Path) | Blocked | Not run |
| T-03 | Edit Tenant, Contact Methods & Official ID | Blocked | Not run |
| T-04 | Archive & Restore Tenant | Blocked | Not run |
| L-01 | Lease List, Filter & Pagination | Blocked | Not run |
| L-02 | Create, Edit & Lifecycle Transitions on Lease Draft | Blocked | Not run |
| L-03 | Lease Documents & Inspections | Blocked | Not run |
| L-04 | Inspection Templates | Blocked | Not run |
| M-01 | `Rent` (`/money?tab=rent`) | Blocked | Not run |
| M-02 | `Received rent` (`/money?tab=receipts`) | Blocked | Not run |
| M-03 | `Expenses` (`/money?tab=expenses`) | Blocked | Not run |
| M-04 | `Deposits` (`/money?tab=deposits`) | Blocked | Not run |
| M-05 | `Scheduled checks` (`/money?tab=checks`) | Blocked | Not run |
| M-06 | `Owner reports` (`/money?tab=reports`) | Blocked | Not run |
| M-07 | `Expense categories` (`/money?tab=categories`) | Blocked | Not run |
| M-08 | `Reporting` (`/money?tab=reporting`) | Blocked | Not run |
| MT-01 | `Issues` Filters & `More filters` | Blocked | Not run |
| MT-02 | Report Issue & Detail Lifecycle | Blocked | Not run |
| MT-03 | Issue Sub-workflows (Quotes, Appointments, Tasks, Evidence, Linked Expenses) | Blocked | Not run |
| MT-04 | `Owner concerns` (`/maintenance?tab=concerns`) | Blocked | Not run |
| PR-01 | Filters, `More filters` & Pagination | Blocked | Not run |
| PR-02 | Create, Edit, Preferences, References & Archive Provider | Blocked | Not run |
| PR-03 | Provider Categories Link & CRUD | Blocked | Not run |
| S-01 | Appearance & Home Refresh | Blocked | Not run |
| S-02 | Navigation Order & Visibility | Blocked | Not run |
| S-03 | AI Assistance (`/settings/ai`) | Blocked | Not run |
| P2-OF-01 | Create Office Property & Multi-Suite CRUD | Blocked | Not run |
| P2-OF-02 | Scheduled Occupancy Lifecycle | Blocked | Not run |
| P2-OW-01 | `Change ownership` & Share Validation | Blocked | Not run |
| P2-OW-02 | Primary Contact Switching & Removal | Blocked | Not run |
| P2-OW-03 | Shared Identity Multi-Role Reuse (`/parties`) | Blocked | Not run |
| P2-PR-01 | Provider Sub-records Lifecycle | Blocked | Not run |
| P2-PR-02 | Provider Full Official ID Reveal & Assignment Gate | Blocked | Not run |
| P2-LS-01 | Draft Rent Terms, Participants & Official ID Gate | Blocked | Not run |
| P2-LS-02 | Renewal Options | Blocked | Not run |
| P2-LS-03 | Inspection Checklist, Correction & Condition Comparison | Blocked | Not run |
| P2-LS-04 | `Void lease` Discovery & Execution | Blocked | Not run |
| P2-MN-01 | Partial / Multi-Period Rent Allocation, Timeliness & Void Expectation | Blocked | Not run |
| P2-MN-02 | Prepaid Check Deposit, Return & Replace | Blocked | Not run |
| P2-MN-03 | Expense Context Edit & Expense Refunds | Blocked | Not run |
| P2-MN-04 | Full Deposit Settlement Lifecycle | Blocked | Not run |
| P2-MN-05 | Owner Rent Report Full Lifecycle | Blocked | Not run |
| P2-MT-01 | Edit Issue & Correct Reporter | Blocked | Not run |
| P2-MT-02 | Quotes, Provider Assignment & Avoided Override | Blocked | Not run |
| P2-MT-03 | Appointments, Cost Context, Linked Expense & Work Journal | Blocked | Not run |
| P2-TK-01 | Tasks Quick Add, Timed Deadlines, Time Zones & DST | Blocked | Not run |
| P2-TK-02 | Waiting Context & Home `Waiting` Tab | Blocked | Not run |
| P2-TK-03 | Task Reminders | Blocked | Not run |
| P2-TK-04 | Conversations Draft → Record → Correct | Blocked | Not run |
| P2-TK-05 | Retained Sources (`/conversations?intake=true`) | Blocked | Not run |
| P2-FL-01 | Attach, Download & Archive Evidence | Blocked | Not run |
| P2-CF-01 | Two-Tab Stale Revision Conflict | Blocked | Not run |

## Confirmed findings

### F1. SMOKE-05 setup races its first Home work queue request

1. Run the official smoke suite on the isolated hosted candidate at `http://localhost:18802`.
2. In SMOKE-05, create a synthetic maintenance issue and schedule a next-day visit.
3. Open `/home` and verify the appointment link. Open the Finish appointment workflow and save a cancellation with a reason.
4. Inspect Home API requests and the browser console captured by the smoke guard.

**Expected result** The appointment renders and its outcome saves. Home reads complete without an unexpected console error.  
**Actual result** `POST /api/maintenance-issues` and `POST /api/maintenance-issues/{issueId}/appointments` returned HTTP 201. `POST /api/maintenance-appointments/{appointmentId}/cancel` and issue cancellation returned HTTP 200. A `GET /api/operator/home/items?collection=needs_action&horizonDays=7&limit=100&cursor=…` returned HTTP 409, logged as “Failed to load resource” in Chromium. The capture did not contain a response body. The follow-up trace placed the cursor request immediately after issue creation and beside appointment creation, while the sign-in landing page was still fetching Home. The old-revision cursor returned 409. The next Home capture had a newer revision and its continuation returned 200. No unexpected 5xx was captured.  
**Cleanup** Synthetic issue and appointment cancellation succeeded in the failing run. SMOKE-05 now leaves Home before its setup writes. The Home card paginator separately waits for a current capture while retaining already loaded rows. Genuine continuation conflicts still stop paging and expose the existing retry message.

### F2. Anonymous Chrome reports a blocked Cloudflare analytics script on live Home

1. Open `https://demo-a.epmdemo.xyz/` in a clean Chrome context.
2. Follow the redirect to `/home` and inspect the browser console.

**Expected result** The signed-out Home shell loads without a browser script policy error.  
**Actual result** For an HTML navigation, `GET /` returned HTTP 307 and `GET /home` returned HTTP 200. The returned page included a `static.cloudflareinsights.com/beacon.min.js` script. Chrome blocked it under `script-src 'self'`. `GET /api/hosted/session` returned the expected anonymous HTTP 401. The signed-in interactive tab reported no errors during its short navigation preflight.  
**Cleanup** No workspace record was created. The signed-in user tab was left open.

### F3. Smoke selectors lagged behind three candidate controls

1. Run `npm run test:smoke` on the candidate using the original smoke selectors.
2. Observe `/providers` during SMOKE-02 and the Home calendar and appointment finish form during SMOKE-05.

**Expected result** The smoke suite locates the visible controls and completes the intended assertions.  
**Actual result** The candidate displays **Add provider** as a button, the Home appointment as a link, and the checkbox text **I confirm this action**. Old selectors timed out on these controls. The failures were locator timeouts. After updating the selectors, all three controls were found and the appointment cancellation request returned HTTP 200.  
**Cleanup** Test-only selectors were updated. The candidate images were built before these test-only edits.

### F4. Four maintenance backend tests fail on the candidate and committed baseline

1. From `application/`, run `.venv/bin/python -m pytest apps/server/app/modules/maintenance/tests -q`.
2. Run the same four failed cases in a clean archive of `90afa3fc`.

**Expected result** The review paths for archived reporter corrections, owner attribution, quote ordering, and backup restore reach their workflow assertions.  
**Actual result** Each case raised a `RuntimeError` requiring `PartyTransactionOperations` in Portfolio fixture reads or writes. Both checkouts reproduced the same failure. These are in-process tests with no browser URL, HTTP response, or browser console.  
**Cleanup** Pytest used isolated ephemeral workspaces. The fixture now shares the real Party operations collaborator with Portfolio, Finance and Maintenance. All 79 tests passed.

### F5. Create lease draft tenant picker rejects its initial request — Fixed locally

1. Open `http://127.0.0.1:18803/leasing` on the initial candidate.
2. Select **Create lease draft** and inspect **Tenant (required)**.

**Expected result** The picker lists seeded active tenants. Larger rosters use the existing search fallback.  
**Actual result** `GET /api/operator/tenants?limit=100&includeArchived=false` returned HTTP 422. The API accepts at most 50 results and the selector had no tenant options. The final candidate sends 50, and the browser regression test finds **Alex Morgan (Demo)** in the selector.  
**Cleanup** The workflow was opened without submitting a lease.

### F6. Task related-record tenant preload returns HTTP 422 — Open, adjacent

1. Open `http://127.0.0.1:18803/tasks?workflow=task.create`.
2. Open **Optional Task details** and choose **Tenant** as **Record type** under **Related record (optional)**.

**Expected result** A small roster loads in the initial selector.  
**Actual result** `GET /api/operator/tenants?limit=100` returned HTTP 422. The UI fell back to a **Search tenant** field. The failed request is logged by the browser.  
**Cleanup** The form was opened without submitting a task. The Task picker is a separate caller from the fixed lease picker.

### F7. Demo seed verifier fails on the first day of the month — Open, adjacent

1. Seed a disposable local demo workspace on December 1, 2026 (Pacific).
2. With the demo server stopped, run `.venv/bin/python demo/verify.py --config <demo-config>` from `application/`.

**Expected result** The verifier accepts the documented first-day baseline, when current-month unpaid rent is due.  
**Actual result** The in-process GET to `/api/rent-expectations?timelinessStatus=late` succeeds with zero matching records. The verifier requires a nonzero result and exits with `Expected at least one unpaid late rent, found 0`. This CLI check has no browser console. The 60 browser tests passed independently.  
**Cleanup** The verifier used the isolated local demo workspace after its server shut down. No hosted data was touched.

### F8. Final candidate rejects the retained hosted Operator database — Open, blocks release

1. Verify the fresh Demo A off-host point with the supported backup runner. The authorized synthetic task was created and cancelled before capture.
2. Activate `sha256:4d46d03ea092195101350b97e0a623c97ee0926db80560883d033b999b3c6a61` with the existing runtime flags, mounts and network.
3. Observe the startup log and probe `http://127.0.0.1:8081/health/ready` inside the replacement. On an isolated SQLite copy made on the GCP VM, compare the Operator table checks using both exact images.

**Expected result** The candidate accepts the existing workspace schema and serves Demo A, with internal readiness HTTP 200 and a healthy Docker check.  
**Actual result** Startup failed with `Hosted workspace could not acquire its validated single-writer runtime`, and internal readiness refused the connection. Gateway logs reported a refused upstream connection and HTTP 502 on `GET /api/hosted/session` and `GET /api/hosted/settings` during the failed rollout. The same SQLite copy passed the previous image and failed the candidate with `Operator checks are incompatible`. The candidate expected `operator_recovery_records.form_key` to allow `lease.correct_start_date`. That key was absent from the live table constraint. Static migration file hashes matched because this CHECK is assembled from the runtime recovery form registry.  
**Cleanup** The failed container was stopped and retained for diagnosis. The prior container was restored with the earlier verified checkpoint still current and retained databases in place. No data restore or database rewrite was performed. Its internal readiness returned HTTP 200, then public authenticated session, settings and property reads all returned HTTP 200. The cancelled backup fixture remains in history as approved.

### F9. Hosted smoke harness inherited authentication into its anonymous probe — Fixed in harness

1. Run SMOKE-01 with `EPM_SMOKE_STORAGE_STATE` pointing to an authenticated canary state.
2. Observe the anonymous `GET /api/properties` request and the console entries for the two intentionally invalid HTML routes.

**Expected result** The anonymous request carries no Cookie header and returns HTTP 401. The known invalid HTML routes return HTTP 404 without failing the browser guard for the expected document response.  
**Actual result** An unconfigured `browser.newContext()` inherited Playwright's default test state, so its request carried a cookie and returned HTTP 200. Explicitly empty storage produced the expected HTTP 401 on the rollback recheck. Network logs for expected 404s used a blank reason phrase under hosted Chrome. The console guard now recognizes the status at the two specific fallback URLs. The Cloudflare analytics CSP errors remain actionable.  
**Cleanup** Smoke-01 took no write actions. No protected browser-state contents were included in the report.

### F10. Smoke expense date used UTC instead of the property date — Fixed in harness

1. Run SMOKE-04 shortly after midnight UTC while the seeded property's local date is still the preceding day.
2. Observe the test's `POST /api/expenses` with `paidOn` set to the UTC date.

**Expected result** The expense uses the date at the selected property and saves with HTTP 201.  
**Actual result** The API returned HTTP 400 with `Paid date cannot be in the future for the property.` The fixture now computes the date and reporting month in the property's configured time zone. The appointment scenario also uses the selected property's date to calculate tomorrow. All five local smoke checks passed after the authentication, 404 and fixture date fixes.  
**Cleanup** The rejected write created no expense. Subsequent local reruns used disposable test fixtures.

## Local read-only candidate browser checks

The first run against the freshly seeded local candidate executed 60 tests. 35 passed and 25 failed. The tests were copied to substitute the original loopback origin with the isolated server port. The runner used a 12-second test timeout and 3.5-second assertion timeout. Many failures were assertions for superseded labels, controls, or seeded counts. The following failed checks are evidence for triage, with no live defect inferred from a failed assertion alone.

| Suite | Check | First failure |
| --- | --- | --- |
| `home.spec.ts:25` | home page shows the day heading, work queue tabs and summary scope | Locator: getByRole('button', { name: 'Refresh', exact: true }) |
| `leasing.spec.ts:76` | maple house lease shows terms and participants | Locator:  getByRole('region', { name: 'Rent terms', exact: true }).getByText('USD 2,150.00', { exact: true }) |
| `leasing.spec.ts:115` | lease detail links to its money records | Locator: getByRole('link', { name: 'View rent and deposits →', exact: true }) |
| `leasing.spec.ts:139` | create lease draft opens the lease workflow | Locator: getByLabel('Contract starts on (required)', { exact: true }) |
| `leasing.spec.ts:149` | birch townhome lease detail shows its late-fee policy and paid assessment | Locator: getByRole('region', { name: 'Late fees', exact: true }) |
| `maintenance.spec.ts:125` | status filter shows the empty state when nothing matches | Test timeout of 12000ms exceeded. |
| `maintenance.spec.ts:136` | opening an issue shows its quotes and returns to maintenance | Locator: getByRole('region', { name: 'Work record', exact: true }).getByRole('region', { name: 'Appointments', exact: true }).getByRole('heading', { name: 'Urgent under-sink leak', exact: true, level: 3 }) |
| `maintenance.spec.ts:173` | owner concerns tab shows the empty state | Locator: getByRole('region', { name: 'Work directory', exact: true }).getByText('No matching recorded items on this page. This does not establish that no problems exist.', { exact: true }) |
| `money.spec.ts:132` | willow house prepayment is a paid future expectation | Test timeout of 12000ms exceeded. |
| `money.spec.ts:156` | expenses tab lists the seeded paid expenses | Locator:  getByRole('region', { name: 'Expenses records', exact: true }).getByRole('article') |
| `money.spec.ts:196` | late fees tab lists paid and unpaid assessments and filters by payment status | Locator: getByRole('region', { name: 'Late fees queue', exact: true }) |
| `money.spec.ts:217` | reporting tab shows late fees received from seeded payments | Locator: getByRole('region', { name: 'Money reporting', exact: true }) |
| `owners.spec.ts:56` | owner search filters by name | Test timeout of 12000ms exceeded. |
| `properties.spec.ts:49` | properties directory lists the seeded demo portfolio | Locator: getByRole('region', { name: 'Property setup', exact: true }).getByRole('region', { name: 'Portfolio occupancy and availability', exact: true }).getByText(/Next leasing opening date: \d{4}-\d{2}-\d{2}/) |
| `properties.spec.ts:80` | property search filters by name and address | Locator: getByText('1 matching properties', { exact: true }) |
| `properties.spec.ts:133` | review status filter isolates the property needing status review | Locator: getByText('1 matching properties', { exact: true }) |
| `properties.spec.ts:172` | archived filter shows the empty directory state | Test timeout of 12000ms exceeded. |
| `properties.spec.ts:196` | create property opens the portfolio create workflow | Locator: getByText('Start with the property name and address, choose its rental layout, and confirm the owners. Occupancy, availability and lease records can be added afterward.', { exact: true }) |
| `providers.spec.ts:61` | providers directory lists the seeded demo providers | Locator: getByRole('region', { name: 'Providers', exact: true }).getByRole('button', { name: 'Create provider', exact: true }) |
| `providers.spec.ts:77` | provider search filters by name | Locator: getByRole('region', { name: 'Provider directory', exact: true }).getByText('1 provider on this page', { exact: true }) |
| `providers.spec.ts:88` | category filter shows the plumbing providers | Locator: getByRole('region', { name: 'Provider directory', exact: true }).getByText('3 providers on this page', { exact: true }) |
| `providers.spec.ts:123` | empty search shows the no-providers state | Locator: getByRole('region', { name: 'Provider directory', exact: true }).getByText('20 providers on this page', { exact: true }) |
| `providers.spec.ts:138` | opening a provider and returning to the directory | Locator: getByRole('region', { name: 'Provider directory', exact: true }).getByText('20 providers on this page', { exact: true }) |
| `tenants.spec.ts:19` | tenant directory prompts for search or browse | Locator: getByRole('region', { name: 'Tenant directory', exact: true }).getByRole('heading', { name: 'Find a tenant', exact: true }) |
| `tenants.spec.ts:75` | browse tenants lists the full demo roster | Test timeout of 12000ms exceeded. |

### Candidate reruns

The first repair recovered eight checks in Home, Providers, and Tenants. The follow-up fixed the lease tenant picker and corrected assertions for the current lease panels, maintenance statuses and concern fixtures, Money pagination, fee calculation facts and date-range input, and directory labels and workflows. The final read-only run passed **60 of 60** with zero flakes or skips.

| Suite | Initial passed | After first repair | Final |
| --- | --- | --- | --- |
| Home | 6 / 7 | 7 / 7 | 7 / 7 |
| Leasing | 4 / 8 | 4 / 8 | 8 / 8 |
| Maintenance | 4 / 7 | 4 / 7 | 7 / 7 |
| Money | 7 / 11 | 7 / 11 | 11 / 11 |
| Owners | 5 / 6 | 5 / 6 | 6 / 6 |
| Properties | 3 / 8 | 3 / 8 | 8 / 8 |
| Providers | 2 / 7 | 7 / 7 | 7 / 7 |
| Tenants | 4 / 6 | 6 / 6 | 6 / 6 |

## Cleanup and resumption

No live test fixtures were created in the baseline preflight. Hosted **Unfinished forms** displayed **0 forms**. Demo A is healthy on the previous image. The staged candidate needs a release decision for the incompatible recovery form constraint (F8). The 72-case interactive pass and all five candidate smoke checks remain pending on a ready new image. No full UI pass was run on the prior release. The rollback smoke first saw a transient 503 after internal readiness. A subsequent authenticated API probe returned 200, and the rollback smoke reached the console gate with the known Cloudflare CSP issue (F2). The serial suite stopped at SMOKE-01. Open findings also include the separate Task tenant preload (F6) and the first-of-month fixture verifier assumption (F7).
