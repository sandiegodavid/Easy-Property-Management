# Module complexity remediation plan

**Complete · 2026-12-13 · All 5 batches complete · 0 warnings remaining**

[Review plan](FULL_CODEBASE_REVIEW_PLAN.md) · [W0 response](../pending_code_review_comments/FULL_REVIEW_2026-12-09_W0_BASELINE_REVIEW_RESPONSE.txt) · [Function inventory](MODULE_COMPLEXITY_INVENTORY.md) · [Quality checks](../CODE_QUALITY.md)

## Goal and baseline

Clear all four measured Ruff rules in non-test server modules while preserving behavior. Start with Admin sign-in and Operator recovery, where a misplaced guard can grant access or strand a workspace. Next protect payment correctness and signed lease terms. Work through evidence and everyday operations after those boundaries are stable.

The December 12 working tree includes the W0–W7 follow-up changes. Ruff 0.16.10 found **768 warnings at 551 definitions in 206 files across 22 modules**. The twelve original hotspots now meet the C901 limit. Some still exceed other limits, including workspace restore. The inventory lists each definition once with all its warnings.

| Order | Scope | C901 complexity >10 | PLR0912 branches >12 | PLR0915 statements >50 | PLR0913 arguments >5 | Clear | Remaining target |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Access, recovery and audit | 53 | 18 | 15 | 72 | 158 | 610 |
| 2 | Finance and owner accounting | 66 | 27 | 18 | 83 | 194 | 416 |
| 3 | Leasing, property and identity | 49 | 10 | 11 | 52 | 122 | 294 |
| 4 | Inspections, files and intake | 26 | 13 | 14 | 30 | 83 | 211 |
| 5 | Operations and governance | 83 | 33 | 16 | 79 | 211 | 0 |
| **Total** | | **277** | **101** | **74** | **316** | **768** | **0** |

Targets assume no unrelated changes. Each batch owns every inventory row in its modules. Close each module with a fresh scan, accounting separately for concurrent additions and verified deletions under the [unused-code plan](UNUSED_CODE_CLEANUP_PLAN.md). A warning measures maintenance cost and does not establish a functional defect.

## Delivery order and focused acceptance tests

Each numbered item is a work sequence. Split it into separately reviewable changes by use case. Start with the named functions, then work through remaining definitions in that module. Within comparable risks, take functions flagged by multiple rules first and argument-only findings last.

### 1. Access, recovery and audit

**Complete · [Batch 1 checkpoint](MODULE_COMPLEXITY_BATCH_1_CHECKPOINT.md)**

All 158 warnings at 119 definitions cleared. The six modules now have zero findings under the four isolated rules. The comparison against `c713c39f` passed with 610 warnings remaining overall. The focused backend run passed 647 tests on macOS. The one skipped Linux-only test passed in Docker. The restore rerun also passed, including a new post-switch failure test. Three focused Playwright tests, contract reproduction, Ruff lint and formatting passed. No Batch 1 blockers remain. Proceed to Finance and owner accounting.

1. **Hosted access (75).** Start at `hosted_access/api/admin_identity.py:25` and `api/operator_recovery.py:156` in that module. Separate route registration from proof checks and response construction. Capture current denial responses before extraction. Test valid, expired, revoked, wrong-origin and replayed proofs, cookie handling and session isolation.
2. **Host agent (30) and hosted recovery (12).** Split backup dispatch by operation and manifest validation by invariant. Keep peer and scope checks before side effects. Test wrong principal, mismatched generation, corrupt manifests, unavailable targets and retry after interruption using disposable fixtures.
3. **Hosted Admin (14), workspace (20) and audit (7).** Split `confirm_control_restore` and `confirm_restore` by preparation, verification, switch and cleanup. Keep lock, transaction and fence ownership explicit. Inject failures before and after switching. Verify the active tree, preserved prior data, audit entries, idempotent replay and backup round trip.

### 2. Finance and owner accounting

**Complete · [Batch 2 checkpoint](MODULE_COMPLEXITY_BATCH_2_CHECKPOINT.md)**

All 194 warnings at 136 definitions cleared. Finance and owner accounting now have zero findings under the four isolated rules. The comparison with `ddeb94b0`, contract reproduction, Ruff and frontend checks passed. Two overlapping backend runs passed 288 and 87 tests respectively. All 18 focused Playwright cases passed across runs. The initial run passed 17, including both Home drill-downs. The Owner report evidence archival test passed on its focused rerun after correcting the attachment check and updating the test to use the current controls.

1. **Finance (185), writes first.** Start with `finance/infrastructure/command_validation.py:204` in `_rent_result`. Separate retained-result validation from calculations. Work through rent and receipts, late fees, deposits and carryover, then expenses and checks. Test exact cents, partial periods, property-local dates, duplicate submissions, stale revisions, reversals and rollback after a failed allocation.
2. **Finance reads and endpoints.** Split expense and rent router registration by operation. Consolidate related query filters behind typed internal inputs. Compare route order, generated contracts, cursor boundaries, archived scope, totals and query counts. Verify Home drill-down and Money agree on the same snapshot.
3. **Owner accounting (9).** Preserve ownership periods and receipt provenance. Verify effective-date boundaries, shared ownership and reconciliation to Finance, including voided receipts.

### 3. Leasing, property and identity

**Complete · [Batch 3 checkpoint](MODULE_COMPLEXITY_BATCH_3_CHECKPOINT.md)**

Cleared 122 warnings at 95 definitions across all four modules. The per-file comparison with `ddeb94b0`, Ruff checks, all 79 route comparisons, contract reproduction, packaged UI and frontend checks passed. Focused validation passed 374 backend tests and 14 Playwright tests. The ownership form now opens Owner Details for contact management. The future lease void test verifies charges exist before checking eligibility. Batch 4 targets inspections, files and intake.

1. **Leases (60).** Begin with `leases/application/service.py:1109` in `action_readiness`. Extract individual eligibility decisions. Compare available actions and denial reasons for drafts, signed, terminated and voided leases. Exercise historical dates, renewal, deposit transfer and retry without changing signed terms.
2. **Portfolio (39).** Split `portfolio/api/router.py:375` by resource. Test occupancy and availability transitions, corrections, time-zone boundaries, scheduled ownership transfers and archive blockers.
3. **Parties (14) and tenants (9).** Separate identity, contact and role validation while preserving independent revisions. Test duplicates, preferred-contact replacement, archived roles and invalid persisted relationships.

### 4. Inspections, files and intake

**Complete · [Batch 4 checkpoint](MODULE_COMPLEXITY_BATCH_4_CHECKPOINT.md)**

Cleared all 83 warnings at 52 definitions. The isolated scan reports zero in these three modules and 211 remaining in Batch 5. The per-file comparison with `b45c0037`, all 42 route comparisons, contract reproduction, Ruff and frontend checks passed. Focused validation passed 190 backend tests and 17 Playwright tests. The final 66-test Files and backup rerun also passed. Next up is Maintenance and vendors.

1. **Inspections (32) and files (22).** Start with inspection command validation and router registration. Isolate evidence eligibility from mutation. Verify comparison evidence, concurrent checklist edits, voided-lease denial, finalization, missing files and failed upload cleanup.
2. **Intake (29).** Separate admission, file staging and retained-data validation around `intake/application/service.py:102`. Test ordered multipart roles, changed bytes on retry, interrupted writes, duplicate admission and recovery without orphaned files.

### 5. Operations and governance

**Complete · [Batch 5 checkpoint](MODULE_COMPLEXITY_BATCH_5_CHECKPOINT.md)**

Cleared all 211 remaining warnings at 149 definitions across all seven modules (`maintenance`, `vendors`, `communications`, `owner_management`, `tasks`, `operator`, and `ai_governance`). The full isolated four-rule scan across all 22 non-test server modules now returns **0 warnings** (768 → 0). All 133 route registrations across the seven routers matched `075ef2ac`, `npm run contracts:check` passed, `ruff check` and `ruff format --check` passed across all 264 Python files, and focused module tests passed (Maintenance 89, Vendors 128, Communications 37, Owner management 103, Tasks 128, AI governance 85, Operator 697 after fixing the pre-existing `test_home_performance.py` inspection fixture, plus 2 complexity-gate script tests). Updated `scripts/check_module_complexity.py`, `docs/CODE_QUALITY.md`, and `AGENTS.md` to enforce zero findings on `C901`, `PLR0912`, `PLR0913`, and `PLR0915` as a required quality gate independent of broader module ignores. Plan closed.

1. **Maintenance (43) and vendors (39).** Start with `maintenance/infrastructure/unit_of_work.py:559`. Group the 24 arguments to `issues_page` by actual filtering and paging responsibilities. Verify combined filters, stable page boundaries and bounded queries. Preserve assignment ID checks and payment eligibility.
2. **Communications (18), owner management (24), tasks (34) and Operator (16).** Begin with `communications/infrastructure/schema_validation.py:157` (complexity 40). Split retained-data checks by relationship. Test invalid links, duplicate follow-ups, closure races, reminder timing, stale draft takeover and Home counts.
3. **AI governance (37).** Split routes and validation by settings, run and decision. Verify disabled access, invalid transitions, evidence scope, recorded decisions and retry without duplicate effects using synthetic providers.

## Rules for each change

- Record existing outputs and add focused characterization tests for uncovered branches before moving logic. Keep public signatures, HTTP fields, error precedence, authorization, schema, transaction boundaries and event order stable.
- Extract named decisions or phases. Keep policy with its owning module. Avoid moving a long branch chain into another oversized function.
- For argument warnings, prefer existing domain types or a cohesive typed input. Preserve FastAPI parameter sources, defaults and validation through explicit dependencies where needed. Compare OpenAPI and exercise the request. Avoid untyped argument bags and arbitrary parameter grouping.
- If a framework signature cannot be reduced without contract drift, record the definition, evidence and decision needed. Keep the finding open. Do not introduce suppressions, change thresholds or broaden exclusions.

## Verification and closure

From `application/`, use the same isolated scan that produced the inventory.

```sh
.venv/bin/ruff check --isolated --no-cache --target-version=py314 \
  --select=C901,PLR0912,PLR0913,PLR0915 --exclude=tests apps/server/app/modules
.venv/bin/python scripts/check_module_complexity.py --base HEAD
```

The first command reports a nonzero exit while violations remain. The second compares excess above each threshold per file and rule against the base commit. Use the pre-change commit instead of HEAD after committing. The original working tree already contains review changes, so capture a fresh pre-slice scan as well. Compare definitions directly because improvements in one function can mask regressions elsewhere in the same file.

For every slice, require no new offending definitions, no per-file rule increase and fewer warnings in the target scope. Run Ruff check and format checks on changed Python files, focused backend tests from the relevant batch, contract checks for API changes and focused Playwright tests for affected operator paths. Use synthetic stores and disposable hosts. No production deployment is needed.

After each slice, add a checkpoint link here with the base revision, changed functions, before and after counts by rule, test results, remaining blockers and next target. Keep the inventory as the original snapshot. Close the plan when the full isolated scan returns zero for all four rules and the comparison and focused checks pass. Make the four-rule scan a required quality check at zero, independent of broader module ignores. Removing unrelated lint exceptions is outside this plan.
