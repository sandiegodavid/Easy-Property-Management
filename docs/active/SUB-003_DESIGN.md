# SUB-003 — Transactional capacity and recovery

[Slices 1–4 complete](#slice-4-checkpoint) · Qualified on isolated fixtures · depends on SUB-002. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

## 1. Centralize evaluation

Define one typed decision for current usage, limit, resulting count, excess and rejection reason. Keep authentication, domain validation and subscription-access checks separate. Preview with the same counting rules as commit. Confirmed capacity conflicts use HTTP 409 with a stable unit_limit_exceeded reason and safe current/required/available values. Distinguish unavailable policy and unknown submission. Avoid definitive rejection when commit status is unknown.

## 2. Guard all writers

Inventory property and Space create, activation, property reactivation, replacement, archive, seed and import paths. Restrict hosted seeds to authorized commands. Require future bulk and approved assistant paths to enter the same boundary. Lock order is maintenance coordination, shared workspace guard, then business write transaction. Avoid recursive acquisition. Read effective access under guard, verify replay, count and stage changes, assert final count before commit. Roll back the complete command on failure. Hold the guard through policy count validation and access commit too. Unrelated existing-unit writes need no counting query.

## 3. Preserve work

Add contextual capacity preview, at-limit explanation, draft return and affected reactivation controls. Keep draft editing and discard available. Show confirmed cross-device conflicts without sending users to unknown-result recovery. Gate View plans on commercial availability. Verify original receipts remain recoverable. Follow parent overage timers and keep ordinary work available. Restore under the existing recovery fence, reconcile access independently and publish a fresh measurement.

## 4. Qualify before enablement

Use separate connections and processes to race last-slot creation and downgrade. Inject policy outage, transaction rollback, interrupted delivery, older restored grants, restart and replay after downgrade. Test real plan edges and synthetic limits, unbounded Pilot, net-neutral edits, restore overage and no extra query on unrelated commands. Verify negative UI paths preserve all data. Keep commercial enforcement fixtures isolated until B. Prove existing Pilot workflows remain unrestricted.

## Slice 1 checkpoint

**Complete in code and focused local validation.** The [shared evaluator](../../application/apps/server/app/modules/hosted_access/application/unit_capacity.py) captures one applied policy and the Portfolio active-unit count. Preview adds a signed net change. A staged evaluation takes the actual resulting count on the caller's transaction. Both evaluate subscription access at the supplied server instant before applying the growth rule. Effective dates are inclusive and expiry is exclusive. An explicit Local or Pilot policy allows unlimited units. Missing hosted terms never grant unlimited access.

The read-only `GET /api/portfolio/unit-capacity?delta=4` returns the current count, net delta, resulting count, additional units required, current available slots, limit, resulting excess, policy revision, eligibility and reason. The authenticated hosted route uses the live Access reader. Standalone uses the explicit local policy. Preview never reserves slots. The generated OpenAPI and TypeScript contracts distinguish decision rejections from readiness and input errors. A read-only Portfolio returns the preview with `X-EPM-Module-Degraded: portfolio`. An allowed preview does not grant write access. [Review and validation](../pending_code_review_comments/SUB-003_aa53726f_REVIEW_RESPONSE.txt)

| Condition | Result |
| --- | --- |
| Valid access and resulting count at most the greater of current count and limit | HTTP 200, including reductions and neutral replacements above the limit |
| Confirmed capacity conflict | HTTP 409 with `unit_limit_exceeded`. At 23 of 25, adding four requires four slots with two available and two excess |
| Expired, cancelled or outside the effective window | HTTP 403 with `subscription_restricted` |
| Missing or invalid applied policy | HTTP 503 with `hosted_entitlement_unavailable`. Only explicit `outcome=rejected` confirms this pre-commit rejection |
| Workspace unavailable or Portfolio reads blocked | HTTP 503 with `workspace_unavailable` or `module_degraded`, without a decision or outcome |
| Negative resulting count or invalid delta | HTTP 422 with `invalid_unit_delta` or `request_validation`, respectively, and a message in `detail` |
| Lost response or unconfirmed server failure | Preserve unknown submission status and reconcile the original attempt. Never infer a conflict from a later preview |

### Focused validation

| Scope | Result |
| --- | --- |
| Evaluator, API, Settings, local policy, Portfolio and workspace audit | 49 passed. Includes 10/25/50/100 and synthetic caps, last slot, overage, Pilot and Local unit 101, server-clock boundaries, policy outage, one policy read per preview, repeated previews, a staged recount and rollback |
| Hosted authentication, two-device Settings and route coverage | 3 passed with local hosted fixtures |
| Chromium Settings and mutation handling | 19 passed. Confirmed rejections retain input. Interrupted requests and ambiguous 503 responses stay unknown |
| Contracts and quality checks | Generated contracts reproduced. Ruff lint and formatting, module complexity, frontend lint, formatting and type checks passed |

No persisted invariant, database schema or workspace audit registry changed. Capacity is an admission rule and valid restored inventories may exceed their limit. No live deployment or assignment change occurred.

## Slice 2 checkpoint

**Implemented and tested locally.** [Portfolio inventory commands](../../application/apps/server/app/modules/portfolio/application/service.py) look up the original receipt and compare its request fingerprint and payload before waiting for capacity. For a new hosted command, [admission](../../application/apps/server/app/bootstrap/subscription.py) reads the live policy under the same workspace guard used for policy delivery. The business transaction rechecks replay and the expected revision, counts before staging, and evaluates the actual final count before commit. A failed decision rolls back the entire command, including audit and receipt. The guard spans commit or rollback. Existing maintenance and authenticated session checks remain in place.

| Writer | Enforcement |
| --- | --- |
| Create property | Count all implicit rentals or explicit suites in one transaction |
| Add, archive or restore a suite | Count the net change. Archived suites remain excluded until restored |
| Archive or restore a property | Count the rentals actually changed with the property, preserving independent archives |
| Property and suite metadata edits, ownership replacement | No capacity query. These commands cannot activate rentals |
| Hosted synthetic data | Manual and assignment provisioning verify the pinned bundle and use the matching disabled, unclaimed initial source. Each seed command uses the same guarded writes. A failed assignment seed stays incomplete and requires inspection |
| Local app and local demo | Explicit standalone policy remains unlimited |
| Future inventory replacement, bulk import and approved assistant commands | No independent production writer exists today. Route through the inventory command boundary, which guards new actions by default. Stage replacements together and evaluate their net count |

[Policy application](../../application/apps/server/app/modules/hosted_access/infrastructure/source_lifecycle.py) checks finite limits against live Portfolio usage under the guard before committing Access. Missing or untrustworthy counts block the assignment. Unlimited Pilot needs no fit check. A replay returns the original receipt. Over-limit exceptions remain outside this slice.

The six capacity-sensitive writes distinguish hosted middleware failures from subscription decisions. Check the error code and explicit rejection before offering plan recovery. Hosted seeds require the provisioning workspace ID and an eligible Access source before setup. Only the separate local fixture uses standalone admission. [Slice 2 review and validation](../pending_code_review_comments/SUB-003_adaf3f0c_REVIEW_RESPONSE.txt). Failure to obtain the guard returns an availability error without a confirmed decision. No schema or workspace audit change was needed. A valid restored workspace may exceed capacity, so the limit applies to new commands only.

### Focused validation

| Scope | Result |
| --- | --- |
| Portfolio, capacity, Access, Admin policy and workspace audit | 142 passed. Includes downgrade rejection at 11 of 10, retry at 10, guard ownership, policy receipt replay and audit checks |
| Manual and assignment provisioning | 15 passed. Includes real pinned seeds, rejection of an over-limit seed and refusal to publish or retry an incomplete assignment |
| Authenticated hosted fixtures | 6 passed. Includes multi-suite rollback, replay after downgrade with the guard unavailable, archive and restore, policy outage, missing guard and no capacity count on a suite rename |
| Contracts and quality | OpenAPI and TypeScript regenerated and reproduced. Ruff lint and formatting, module complexity, frontend lint, formatting and type checks passed |

## Slice 3 checkpoint

**Complete in code and focused local validation.** Property and rental creation and reactivation preview the proposed count. Property reactivation uses the rentals that return with the property. At capacity, operators can manage units or edit a draft. The form blocks submission during an unavailable or failed check and explains the shortfall. A confirmed capacity rejection keeps input editable. An uncertain write still requires reconciliation against its original receipt.

Managing units from an edited form saves the draft first. The breakdown links back and the Properties directory retains a return link in the same tab. Unfinished forms remains available across sessions. Returning rechecks capacity and requires explicit submission. Commercial plan navigation remains hidden until milestone B.

Restore counts the switched database under the maintenance fence and shared policy guard before releasing the binding. Access retains its current terms and records the measurement independently of the backup. Excess usage permits recovery and existing-unit work. A continuous excess keeps its start date. A new excess after a verified return to capacity starts a new timer. If the previous database is unreadable, recovery conservatively retains an existing start date. Settings and private source inspection use live counts. Admin receives the overage start on normal observation refresh.

Home reminders can be dismissed for the browser session and recur at seven and 30 days. Settings retains the explanation. Admin flags review at 30 days only for fresh, matching observations with eligible terms. The new fields belong to Access and Admin operational stores. Operator workspace invariants and the audit registry are unchanged.

| Focused validation | Result |
| --- | --- |
| Restore, usage, evaluation, Admin observations and workspace audit | 78 passed, including first, continuous and recurring overage |
| Access schema and lifecycle fences | 44 passed after updating the Admin projection fixture |
| Hosted business composition | 6 passed, including replay and guarded inventory changes |
| Packaged Playwright workflows | 6 passed, including suite counts, full and partial restore, saved draft return, cross-device rejection and interrupted creation |
| Hosted Settings component tests | 20 passed, including seven-day and 30-day reminders |
| Quality | Contract reproduction and wheel verification, Ruff checks and formatting, module complexity, frontend lint, formatting and type checking passed |

## Slice 4 checkpoint

**Complete on disposable local stores.** This slice adds regression tests. Commercial limits remain isolated to fixtures. Pilot stays unlimited and milestone B owns commercial enablement.

The [process tests](../../application/apps/server/app/modules/hosted_access/tests/test_h04_hosted_business_composition.py#L1062) use an authenticated Operator request and a spawned process opening independent SQLite connections. A second server correctly refused the same workspace during harness development. The competing process therefore invokes Portfolio admission and the owning service directly or applies a policy through SourceLifecycle. A pipe coordinates lock attempts. The second writer must observe actual file-lock contention before the first can proceed.

| Starting with one active unit and a limit of two | Observed outcome |
| --- | --- |
| Two creates compete | One creation committed. The other returned 409. Two units remained. |
| Create takes the guard before downgrade to one | Creation committed. The source denied the downgrade and retained the two-unit limit. |
| Downgrade takes the guard first | The one-unit assignment committed. Creation returned 409. The original creation receipt replayed without changing inventory, audit or operation counts. |

### Focused validation

| Scope | Result |
| --- | --- |
| Hosted business composition | 15 passed. Includes all three races, multi-suite rollback, policy outage, middleware denial, unrelated edit count checks and two-device access. Starter, Growth, Professional, Business and Trial accepted 10, 25, 50, 100 and 100 units respectively and rejected the next unit. Pilot accepted 101 suites and a further rental. |
| Evaluator, Portfolio, Admin delivery and recovery | 49 passed. Includes synthetic limits, net-neutral edits, transaction rollback, worker restart after a lost acknowledgement, older Admin restore, retained grant checks and restored overage under current Access terms. |
| [Portfolio Playwright](../../application/apps/web/tests/portfolio-status.spec.ts#L2180) | 8 passed. Confirmed 403, 409 and 503 rejections preserved all entered address and name fields. Paused checks blocked cached approvals. Four proposed suites at 23 of 25 showed a two-unit shortfall, survived draft return and were discarded without a property write. Interrupted submission used original-result lookup. |
| Hosted Settings components | 23 passed. Includes unlimited presentation, capacity thresholds, restricted terms, reminders and denied session storage. |

No deployment, production assignment or runtime change was made. The existing capacity instructions in [daily operation](../../manual/daily-operation.md#check-workspace-capacity) still apply. No schema or persisted invariant changed, so the Operator workspace audit registry is unchanged. Future import and assistant writers still require their own integration tests when implemented.

Ruff lint and formatting, module complexity, frontend lint, formatting, type checking and `git diff --check` passed.
