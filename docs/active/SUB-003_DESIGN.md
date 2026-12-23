# SUB-003 — Transactional capacity and recovery

In progress · [Slice 1 complete](#slice-1-checkpoint) · depends on SUB-002. [Subscription contract and acceptance matrix](../hosting/design/mvp/workspace-subscriptions.md) · [Backlog](../FEATURE_BACKLOG.md#workspace-subscriptions) · [Hosted implementation contracts](../hosting/design/mvp/implementation-contracts.md)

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

**Next steps.** Slice 2 must acquire the shared guard, verify replay, capture live terms and count, and evaluate the staged count before commit across all inventory writers. Slice 3 owns form previews and conflict recovery. Slice 4 owns multi-process races and recovery qualification. Existing writes remain unchanged.
