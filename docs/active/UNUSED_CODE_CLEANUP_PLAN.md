# Full Codebase Unused-Code Review & Cleanup Plan

- **Status:** Approved — Decisions locked; ready to start Phase A (read-only discovery; no code changes)
- **Date:** 2026-12-12 (updated 2026-12-13)
- **Baseline Revision:** `hosted_mvp` @ `03132328`
- **Owning Index:** [Active designs and remaining work](README.md)
- **Related Plans & Authorities:**
  - [Full Codebase Review Plan](FULL_CODEBASE_REVIEW_PLAN.md)
  - [Application Architecture](../ARCHITECTURE.md)
  - [Hosted MVP Live Architecture (`H01–H06`)](../hosting/ARCHITECTURE.md)
  - [Frontend Architecture](../ui/frontend-architecture.md)
  - [Database Schema Master](../database/overview.md)
  - [Implementation Quality Policy](../CODE_QUALITY.md)

---

## 1. Objective & Scope

Systematically audit the entire Easy Property Management (Stedana) codebase to identify, verify, and safely remove unused code, orphaned files, dead CSS, stale scripts/configs, and unused dependencies—without breaking dynamic runtime wiring, hosted operations, database migration history, or active tests.

The work is strictly split into two phases:

1. **Phase A — Read-Only Discovery & Verification (Waves 0–6):** Run automated static sweeps, manually verify every candidate against all runtime/build/deploy/runbook entrypoints, and record only verified findings in `docs/pending_code_review_comments/`. **Zero code is modified during Phase A.**
2. **Phase B — Approved Cleanup Execution (Slices 1–5):** Remove confirmed unused code in small, cohesive, independently validated slices after user review of the Phase A findings.

### In Scope (`application/`)

| Layer | Paths | Target Unused-Code Categories |
| --- | --- | --- |
| Backend Python (`apps/server/`) | `app/__main__.py`, `app/bootstrap/`, `app/platform/`, `app/hosted_candidates/`, `app/modules/` (22 modules) | Unreferenced modules, classes, functions, private helpers, constants, Pydantic schemas, protocol methods, unused imports/locals, unreachable branches, orphaned FastAPI endpoints |
| Frontend TypeScript & React (`apps/web/`, `packages/ui/`) | `apps/web/src/{app,admin,central,features,shared,workflows}/`, `apps/web/src/main.tsx`, `packages/ui/` | Orphaned files, unused exports/components/hooks/types/props, dead routes, dead feature flags, unused locals/parameters |
| Stylesheets | `apps/web/src/style.css` (~142 KB), component CSS | Unused class selectors, unused CSS custom properties (`--*`), duplicate/overridden dead rules |
| Packages & Dependencies | `application/pyproject.toml`, `application/package.json`, `application/packages/` (`contracts`, `ui`, `test-support`) | Unused Python/npm dependencies, empty placeholder packages, unused npm scripts |
| Database Artifacts | `application/database/` | Superseded/unreferenced migration directories or helper scripts (never mutating active/applied schema history) |
| Deployment, Scripts, Demo & Test Harnesses | `application/deploy/`, `application/scripts/`, `application/demo/`, `application/playwright.*.config.ts`, `tests/` | Legacy deployment stacks, one-off migration/cleanup scripts, unused Playwright configs, orphaned test helpers, tests that only exercise removed dead production code |

### Explicit Exclusions

- **Generated artifacts:** `packages/contracts/src/generated/`, `dist/`, `admin_build/`, `central_build/`, and lockfiles are never hand-edited; they are regenerated/verified via `npm run contracts:generate` / `npm run contracts:check` and build commands if Phase B removes an API endpoint.
- **Applied database schema & migration history:** No live tables, columns, indexes, or applied Alembic revisions may be dropped or rewritten as "dead code" without a dedicated forward-only migration decision.
- **Archived documentation:** `docs/archive/` is historical record and out of scope.
- **Intentional empty/guarded hooks:** Features deliberately stubbed or gated for Free Pilot (such as `ai_governance`'s empty production registry verified by tests) are not dead code.

---

## 2. Safety Guardrails & False-Positive Prevention

Static dead-code tools produce high false-positive rates in FastAPI + SQLAlchemy + React + Docker + systemd repositories. Every candidate **must** pass this liveness verification checklist before being recorded as removable:

1. **Python Dynamic & Framework Entrypoints**
   - FastAPI route decorators (`@router.get/post/put/patch/delete`), `Depends(...)`, lifespan hooks, and middleware.
   - Pydantic model fields, `@field_validator`, `@model_validator`, and serializer hooks.
   - SQLAlchemy ORM mapped classes/columns, `@event.listens_for`, and Alembic `upgrade()`/`downgrade()`.
   - Structural typing (`typing.Protocol`) methods implemented by adapters wired in `app/bootstrap/`.
   - Registry-based dispatch (`command_specs`, `command_history`, `remediation_registry`, `schema_resources`).
   - CLI / host-service entrypoints (`python -m app`, `operator_backup_runner.py`, `host_agent`, `install_services.py`, `diagnose_workspace.py`, `remediate_workspace.py`).
   - `pytest` fixtures, `conftest.py` hooks, and `unittest.TestCase` lifecycle methods (`setUp`, `tearDown`, `test_*`).
2. **Frontend & CSS Dynamic Entrypoints**
   - All three Vite app entrypoints: Operator (`index.html` / `main.tsx`), Admin (`vite.admin.config.ts`), and Central (`vite.central.config.ts`).
   - React Router routes and lazy/dynamic imports.
   - Dynamic CSS class construction (template literals such as `` `badge-${status}` ``), `data-*` attribute selectors, and Playwright test selectors (`data-testid`, class locators).
   - Exports consumed by `scripts/workflow-contracts.mjs` or `apps/web/component-tests/` / `tests*`.
3. **Operational & External Callers**
   - Shell scripts and Python helpers invoked by Dockerfiles (`Dockerfile.operator`, `Dockerfile.admin`, `local-test/Dockerfile`), systemd units, Caddyfiles, `package.json`, `pyproject.toml` (`package-data`), `manual/`, or `docs/hosting/operations/` runbooks.

### Candidate Classification Rubric

Every verified finding is tagged with exactly one classification so approval decisions are unambiguous:

| Tag | Meaning | Default Action in Phase B |
| --- | --- | --- |
| `SAFE_DELETE` | Proven unreachable from all runtime, build, deploy, test, and runbook entrypoints; zero external callers. | Remove directly in Phase B. |
| `CASCADING_DELETE` | Backend code (endpoint, schema, service, or platform helper) whose *only* live callers are confirmed-dead UI/script/upper-layer code from an earlier wave. | Remove in Phase B alongside (or immediately after) its dead caller, regenerating OpenAPI contracts if an endpoint is removed. |
| `TEST_ONLY_PROD` | Production code whose *only* callers are unit/integration tests (dead in real execution). | Requires explicit owner sign-off to remove both the production code and its obsolete tests. |
| `LEGACY_ARTIFACT` | Superseded directory, script, config, or deployment stack (e.g., old demo/VM tooling or superseded migration folder). | Requires explicit owner sign-off before deletion + runbook/doc link cleanup. |
| `KEEP_DYNAMIC` | Statically unreferenced, but confirmed live via framework reflection, dynamic CSS, CLI, or runbook. | Document briefly in discovery notes and do **not** delete. |

---

## 3. Phase A — Read-Only Discovery & Verification

### Phase 0: Automated Mechanical Discovery Sweep

Run read-only static analyzers using tools already present in `application/.venv` and `application/node_modules` (plus small read-only scratch scripts in the agent scratch directory; no new third-party dependencies required):

| Sweep | Mechanism / Command (from `application/`) | What It Surfaces |
| --- | --- | --- |
| **0.1 Python unused imports, locals & commented code** | `.venv/bin/ruff check --select F401,F841,F811 apps/server scripts demo deploy database` | Unused imports, unused local variables, and shadowed unused definitions across all Python trees. |
| **0.2 Python whole-program AST reference graph** | Read-only AST script scanning `apps/server/app`, `scripts`, `demo`, `deploy`, `database` | Unreferenced `.py` files, top-level functions/classes/constants, private `_helper` methods, and module-level dead symbols, cross-checked against tests, Dockerfiles, and shell scripts. |
| **0.3 FastAPI route usage matrix** | Read-only script extracting all registered routes from OpenAPI / routers and matching against `apps/web/src/`, `scripts/`, `deploy/`, `demo/` | Backend endpoints with zero frontend, script, or hosted-ops callers (distinguishing active admin/smoke/recovery endpoints from dead endpoints). |
| **0.4 TypeScript unused locals & parameters** | `npx tsc --noEmit --noUnusedLocals --noUnusedParameters` (per tsconfig, CLI flags only) | Unused variables, imports, and function parameters across `apps/web` and `packages/ui`. |
| **0.5 Frontend TS/TSX reachability & export graph** | Read-only Node script using the repo's `typescript` compiler API rooted at Operator, Admin, Central Vite entries + Playwright configs | Orphaned `.ts`/`.tsx` files, unused named/default exports, unused React components/hooks/types, and dead re-exports. |
| **0.6 CSS selector & custom-property audit** | Read-only parser on `apps/web/src/style.css` cross-referenced against all `.tsx`/`.ts`/`.html` files | Unused CSS classes, IDs, and `--*` variables (with explicit dynamic-prefix guardrails). |
| **0.7 Dependency & script inventory** | Cross-reference `pyproject.toml` imports and `package.json` deps/scripts against all source/config/deploy files | Unused Python packages, unused npm dependencies/devDependencies, unused npm scripts, and unused Playwright configs. |
| **0.8 Repo-wide artifact & directory inventory** | Reference grep for every file under `deploy/`, `scripts/`, `database/`, `demo/`, `packages/`, `apps/web/src/features/` | Superseded directories and orphaned scripts (e.g., `deploy/hosted-demo/`, `database/*-sqlite-migrations/`, `database/postgres-migrations/`, `packages/test-support/`, `apps/web/src/features/`, legacy `epm-release-vm*.sh`). |

**Phase 0 Deliverable:** `docs/pending_code_review_comments/UNUSED_CODE_<YYYY-MM-DD>_W0_AUTOMATED_SWEEP_COMMENTS.txt` (raw verified signal summary + hotspot counts per wave).

---

### Top-Down Verification Waves (Waves 1–6)

Waves are ordered **top-down along the dependency graph** (External/Infra Entrypoints → Frontend UI → Backend Composition/Domain → Backend Platform/Bootstrap → Tests). Each wave feeds its verified-dead symbols/files into the exclusion set for subsequent waves so **cascading dead code** (e.g., a backend endpoint, schema, service method, or platform helper whose only caller was dead UI code) is automatically surfaced in a single Phase A pass.

Each wave manually verifies the Phase 0 candidates within its bounded slice, filters out `KEEP_DYNAMIC` false positives, and writes an actionable plain-text report to `docs/pending_code_review_comments/UNUSED_CODE_<YYYY-MM-DD>_W<N>_<AREA>_COMMENTS.txt`.

| Wave | Scope (Paths) | Specific Audit Focus & Known Hotspots to Verify |
| --- | --- | --- |
| **Wave 1: Orphaned Files, Legacy Infra, Scripts & Dependencies** | `application/deploy/`, `application/scripts/`, `application/database/`, `application/demo/`, `application/packages/`, `application/playwright.*.config.ts`, `pyproject.toml`, `package.json` | Verify whether `deploy/hosted-demo/`, `database/admin-sqlite-migrations/`, `database/hosted-access-sqlite-migrations/`, `database/postgres-migrations/`, `packages/test-support/`, `apps/web/src/features/`, `apps/server/app/hosted_candidates/`, legacy VM scripts (`epm-release-vm.sh`, `epm-release-cleanup-vm.sh`, `release_cleanup.py`, `release_demo.py`, `pilot0_recovery_form_upgrade.py`, `create_web_test_command_list.sh`, `web-test-commands.txt`) are still referenced by any test, workflow, or runbook. Audit unused dependencies and Playwright configs. |
| **Wave 2: Frontend Apps, Shared UI, Workflows & CSS** | `apps/web/src/{app,admin,central,shared,workflows}/`, `packages/ui/`, `apps/web/src/style.css` | Orphaned components/hooks/helpers/types, unused props and workflow constants, dead routes/redirects, unused CSS classes and custom properties in `style.css` (142 KB), and unused `packages/ui` exports. Outputs the verified-dead UI caller set so Waves 3–5 exclude dead UI calls when checking backend reachability. |
| **Wave 3: Backend Operational & Composition Modules + API Route Matrix** | `modules/{maintenance,vendors,owner_management,tasks,communications,ai_governance,operator}/` + full FastAPI route-usage matrix (excluding Wave 1–2 dead callers) | Dead composition/aggregation helpers in `operator/`, unused query/projection helpers, dead schemas/commands across maintenance/vendors/tasks/comms/owner_management (preserving intentional `ai_governance` Free-pilot gates), and cascading-dead API endpoints whose only caller was dead UI/script code (`CASCADING_DELETE`). |
| **Wave 4: Backend Financial & Core Domain Modules** | `modules/{finance,owner_accounting,portfolio,leases,parties,tenants,inspections,files,intake}/` (excluding Wave 1–3 dead callers) | Dead service methods, obsolete DTOs/Pydantic schemas, unused repository/UoW query helpers, superseded validation helpers, unreachable branches, and cascading-dead endpoints/services. |
| **Wave 5: Backend Platform, Bootstrap & Hosted/Security** | `apps/server/app/__main__.py`, `bootstrap/`, `platform/`, `modules/{hosted_access,host_agent,hosted_admin,hosted_recovery,workspace,audit}/` (excluding Wave 1–4 dead callers) | Unused platform utilities, superseded compatibility shims left over from `command_history` migration or `hosted_recovery` refactors, unused bootstrap adapter/protocol methods, and dead error classes/helpers—catching any lower-layer code orphaned by Waves 1–4. |
| **Wave 6: Tests & Test Support** | `apps/server/**/tests/`, `apps/web/{tests,tests-hosted,tests-recovery,tests-smoke,component-tests}/`, `scripts/tests/` | Dead test helpers/fixtures, unused mock classes, obsolete tests targeting `TEST_ONLY_PROD` or `CASCADING_DELETE` code, and leftover duplicate test boilerplate. |

**Consolidated Phase A Deliverable:** `docs/pending_code_review_comments/UNUSED_CODE_<YYYY-MM-DD>_MASTER_SUMMARY.txt` summarizing total verified candidates by tag (`SAFE_DELETE`, `CASCADING_DELETE`, `TEST_ONLY_PROD`, `LEGACY_ARTIFACT`), estimated LOC reduction per wave, and open owner decisions (especially for `CASCADING_DELETE`, `TEST_ONLY_PROD`, and `LEGACY_ARTIFACT` items).

---

## 4. Phase B — Phased Removal Strategy (Post-Approval)

No code is deleted until the user reviews the Phase A master summary and approves the scope (including explicit decisions on `TEST_ONLY_PROD` and `LEGACY_ARTIFACT` items). Removals are then executed in **five cohesive, low-risk slices**—never mixing functional changes with cleanup:

| Slice | Scope | Risk | Notes |
| --- | --- | --- | --- |
| **Slice 1: Mechanical Python & TS Cleanup** | `SAFE_DELETE` unused imports, locals, parameters, private helpers, and dead branches | Very Low | Zero public API or file-layout impact. |
| **Slice 2: Frontend Exports, Orphaned Files & CSS** | `SAFE_DELETE` unused frontend files, components, hooks, types, `packages/ui` exports, and verified unused `style.css` selectors/variables | Low–Medium | Verify dynamic class names and run component + browser smoke tests. |
| **Slice 3: Backend Internal Dead Code** | `SAFE_DELETE` unreferenced backend modules, classes, functions, schemas, and unused protocol/adapter methods (re-running Phase 0 backend sweep after Slice 2 to catch any newly unreferenced code) | Medium | Keep module boundaries intact; run focused module tests + platform integrity tests. |
| **Slice 4: Approved `CASCADING_DELETE`, `TEST_ONLY_PROD` & Dead Endpoints** | Owner-approved cascading-dead backend code, dead production code + obsolete tests, and unused API endpoints (if any) | Medium | If any FastAPI route/schema changes, run `npm run contracts:generate` and `npm run contracts:check`. |
| **Slice 5: Approved `LEGACY_ARTIFACT`, Dependencies & Docs** | Owner-approved legacy dirs/scripts/configs, unused `pyproject.toml`/`package.json` entries, and `docs/` / `manual/` link cleanup | Medium | Run packaging/rollout tests and verify Docker/wheel builds are unaffected. |

After each slice:
- Update status and checkpoint notes in this plan document.
- Save a plain-text response alongside each wave report in `docs/pending_code_review_comments/` (`*_REVIEW_RESPONSE.txt`) per `AGENTS.md`.

---

## 5. Validation & Test Matrix (Applied During Phase B)

Every Phase B slice must pass its applicable validation checks before moving to the next slice:

| Validation Area | Commands / Checks (from `application/`) | Required For |
| --- | --- | --- |
| **Python lint & formatting** | `.venv/bin/ruff check <changed files>` and `.venv/bin/ruff format --check <changed files>` | Slices 1, 3, 4, 5 |
| **Frontend lint, format & typecheck** | `npm run lint`, `npm run format:check`, `npm run typecheck` | Slices 1, 2, 4, 5 |
| **OpenAPI contract parity** | `npm run contracts:check` (after `npm run contracts:generate` if endpoints changed) | Slices 3, 4 |
| **Multi-app frontend builds** | `npm run build && npm run build:admin && npm run build:central` | Slices 2, 4, 5 |
| **Focused backend unit/integration tests** | `.venv/bin/pytest <affected module/test paths>` (full suite after cross-cutting platform/bootstrap/API removals) | Slices 1, 3, 4, 5 |
| **Schema & persistence validation** | Existing schema/command-history validation tests (confirm zero unintended DDL/migration drift) | Slices 3, 4, 5 |
| **Packaging, rollout & hosted ops tests** | `.venv/bin/pytest scripts/tests/ apps/server/app/modules/hosted_recovery/tests/` | Slices 3, 5 |
| **Frontend component & browser smoke tests** | `npm run test:components`, `npm run test:smoke`, `npm run test:hosted` (as applicable to touched UI/CSS) | Slices 2, 4 |
| **Documentation & runbook links** | Verify `docs/` and `manual/` contain no broken references to removed files/scripts | Slice 5 |

---

## 6. Confirmed Scope Decisions

1. **Scope of legacy artifacts — Accepted (Include):** Audit superseded deployment/migration directories and legacy scripts (`deploy/hosted-demo/`, `database/postgres-migrations/`, `database/*-sqlite-migrations/`, legacy VM release scripts) as `LEGACY_ARTIFACT` candidates for per-item sign-off before deletion.
2. **Dead API endpoints & OpenAPI contracts — Accepted (Flag for review):** Flag backend endpoints with zero live UI/script/runbook callers as `CASCADING_DELETE` or `TEST_ONLY_PROD` candidates for case-by-case approval (regenerating contracts via `npm run contracts:generate` only if removed in Phase B).
3. **CSS cleanup depth — Accepted (Include):** Audit `apps/web/src/style.css` (142 KB) for unused selectors and custom properties in Wave 2, with strict dynamic-class guardrails and Playwright verification in Phase B.
