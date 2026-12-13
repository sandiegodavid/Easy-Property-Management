# Batch 5 · Operations and governance

2026-12-13 · Base `075ef2ac` · [Remediation plan](MODULE_COMPLEXITY_REMEDIATION_PLAN.md) · [Original inventory](MODULE_COMPLEXITY_INVENTORY.md)

## Results

| Module | Flagged definitions | C901 | PLR0912 | PLR0915 | PLR0913 | Warnings before | After |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Maintenance | 31 | 17 | 5 | 3 | 18 | 43 | 0 |
| Vendors | 23 | 15 | 8 | 4 | 12 | 39 | 0 |
| Communications | 13 | 9 | 2 | 1 | 6 | 18 | 0 |
| Owner management | 16 | 11 | 5 | 2 | 6 | 24 | 0 |
| Tasks | 25 | 13 | 7 | 2 | 12 | 34 | 0 |
| Operator | 15 | 7 | 1 | 0 | 8 | 16 | 0 |
| AI governance | 26 | 11 | 5 | 4 | 17 | 37 | 0 |
| **Total** | **149** | **83** | **33** | **16** | **79** | **211** | **0** |

The isolated Ruff 0.16.10 four-rule scan across all non-test server modules fell from 211 to **0 warnings** (clearing all 768 warnings from the original baseline across all 22 modules). No lint rules, thresholds, or exclusions were relaxed.

## Implementation

- **Maintenance.** Grouped `issues_page` filtering and paging parameters into `IssueFilter` and `IssuePage` in `application/ports.py` and `infrastructure/unit_of_work.py`. Added dynamic `_current_readers()` in `SQLiteMaintenanceUnitOfWork` so reader overrides remain live. Split issue, appointment, cost, work-journal, and retained command/schema validation into focused helpers. Preserved positional and keyword compatibility on `create_follow_up`.
- **Vendors.** Split provider, category, and assignment command/schema validation and service orchestration into dedicated helpers. Removed dead private `_matches` in `infrastructure/unit_of_work.py` and typed audit/search parameter bundles.
- **Communications.** Introduced `CommunicationListQuery` and split retained-data schema validation (previously complexity 40) by relationship and audit invariant. Grouped router query parameters via FastAPI `Depends` helpers.
- **Owner management.** Split concern lifecycle, create/patch command validation, schema validation, and raised-date window scanning into cohesive helpers while preserving existing error precedence.
- **Tasks.** Preserved SQLite's 6-argument UDF arity on `next_transition(*args)`. Split task editing, waiting-state validation, mutation validation, transaction operations, and retained schema checks into smaller focused helpers.
- **Operator.** Preserved SQLite's 8-argument UDF arity on `_projection(*args)` in `coverage_attention_reader.py`. Split Home item validation (`_validate_item_identity`, `_validate_item_reasons`, `_validate_item_children`, `_validate_item_amounts`), directory/overview services, cursors, and retained schema checks.
- **AI governance.** Split `AiExternalEffectService._execute` into reservation, dispatch, and completion phases; split `AiGenerationCoordinator.run`, `_policy_error`, `update_settings`, and `_decide` into cohesive helpers; split retained draft, exact-schema, command-operation, and run-audit validation in `schema_validation.py`.
- **Routing.** Split all 7 routers by resource/endpoint group and grouped multi-parameter query filters via FastAPI `Depends` helpers. Verified all 133 endpoints across the 7 routers (`maintenance`: 26, `vendors`: 23, `communications`: 8, `owner_management`: 18, `tasks`: 23, `operator`: 14, `ai_governance`: 21) match `075ef2ac` in exact registration order, method, path, `operation_id`, and handler name.
- **Required quality gate.** Updated `application/scripts/check_module_complexity.py` to enforce zero findings by default across non-test `apps/server/app/modules` for `C901`, `PLR0912`, `PLR0913`, and `PLR0915` independent of `application/pyproject.toml`'s broader module ignores (preserving `--base` for historical delta checks), added a unit test in `application/scripts/tests/test_module_complexity.py`, and documented the zero-tolerance gate in `docs/CODE_QUALITY.md` and `AGENTS.md`.
- **Manual review.** No HTTP contract, database schema, or operator workflow changed; no `manual/` updates were required.

## Focused validation

| Area | Evidence | Result |
| --- | --- | --- |
| Maintenance | `pytest apps/server/app/modules/maintenance/tests -q` | 89 passed |
| Vendors | `pytest apps/server/app/modules/vendors/tests -q` | 128 passed |
| Communications | `pytest apps/server/app/modules/communications/tests -q` | 37 passed |
| Owner management | `pytest apps/server/app/modules/owner_management/tests -q` | 103 passed |
| Tasks | `pytest apps/server/app/modules/tasks/tests -q` | 128 passed |
| AI governance | `pytest apps/server/app/modules/ai_governance/tests -q` | 85 passed |
| Operator | `pytest apps/server/app/modules/operator/tests -q` (initial run: 693 passed, 4 failed; fixed `home_registry.py` amount validation, `create_follow_up` kwargs, and the pre-existing `test_home_performance.py` move-in inspection fixture, then reran `test_home_contracts.py` + `test_recovery_composition.py` (95 passed) and `test_home_performance.py` (3 passed)) | 697 passed |
| Complexity gate script | `pytest scripts/tests/test_module_complexity.py -q` | 2 passed |
| Contracts and routing | `npm run contracts:check` and AST route-order comparison against `075ef2ac` across all 133 endpoints | Passed |
| Lint and formatting | `ruff check` and `ruff format --check` across all 264 Python files in Batch 5 modules and complexity scripts, plus `git diff --check` | Passed |
| Complexity | Isolated Ruff four-rule scan, `scripts/check_module_complexity.py` (zero gate), and `scripts/check_module_complexity.py --base HEAD` | 0 warnings across all 22 modules |

## Plan closure

All 5 batches are complete, the full isolated scan across `apps/server/app/modules` returns 0 warnings for `C901`, `PLR0912`, `PLR0913`, and `PLR0915`, and `scripts/check_module_complexity.py` enforces zero findings as a required quality check. The module complexity remediation plan is closed.
