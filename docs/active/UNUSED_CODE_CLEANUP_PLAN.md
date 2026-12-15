# Full Codebase Unused-Code Review & Cleanup Plan

- **Status** — Phase A (Waves 0–6) and Phase B (Slices 1–5 for approved scope) complete. Retained and held findings documented separately.
- **Updated** — 2026-12-14
- **Discovery baseline** — `hosted_mvp_2` at `cfb0e0084612b3002033c1681b18a47876fff641` (clean worktree; 1,778 tracked files; manifest SHA-256 `1ccf845f0875bd707c77486da1a179ddc8ce584c432c93dab396a9e59c765395`). Planning reference was `47efdb10adf4a962a88a447824fa8b66a585130c`.
- **Owning index** — [Active designs and remaining work](README.md)
- **Review** — [Findings](../pending_code_review_comments/UNUSED_CODE_CLEANUP_PLAN_REVIEW_COMMENTS.txt) and [response](../pending_code_review_comments/UNUSED_CODE_CLEANUP_PLAN_REVIEW_RESPONSE.txt)

Use the [full review plan](FULL_CODEBASE_REVIEW_PLAN.md), [application architecture](../ARCHITECTURE.md), [hosted architecture](../hosting/ARCHITECTURE.md), [frontend architecture](../ui/frontend-architecture.md), [database overview](../database/overview.md), [project lifecycle](../PROJECT_LIFECYCLE.md), [quality policy](../CODE_QUALITY.md) and [project guidance](../../AGENTS.md) as authorities.

## 1. Scope and approval boundary

Find unused code and artifacts across the application while preserving supported behavior, contracts, operations and test coverage. Paths below are relative to `application/` unless explicitly identified as repository paths.

1. **Phase A, Waves 0–6.** Inspect source and record evidence. Write only discovery reports and checkpoints. Keep scratch analysis, caches and disposable environments outside the source tree. Do not install new analysis dependencies into the project, regenerate tracked files or modify application code.
2. **Phase B, Slices 1–5.** Present the master summary for approval first. Remove only approved IDs whose evidence still holds. Keep functional changes separate from cleanup.

| Boundary | Review scope |
| --- | --- |
| Python | `apps/server/app/` including CLI, bootstrap, platform, hosted candidates and all modules. Review files, classes, methods, schemas, protocols, imports, locals, constants, unreachable branches and routes. |
| Frontend | Operator, Admin and Central HTML and Vite entries, all of `apps/web/src/`, shared UI, workflows, feature flags, routes, exports, hooks, props, types and all tracked stylesheets. |
| Tooling and packages | Workspace manifests, `pyproject.toml`, contracts, UI, test support, dependencies, npm scripts, Playwright configs and release/build tooling. |
| Operations and storage | Deployment stacks, scripts, demo tooling and database directories, including empty placeholders and helper scripts. Check repository-level automation, manuals and active runbooks for callers. |
| Tests | Backend, script, demo, component and browser suites, fixtures, setup hooks, test helpers and tests of proposed retirements. |

### Protected inputs

- Follow the current greenfield policy until AI triage ships. Keep the latest format and all resources required to create and validate current stores, including convention-resolved migration paths in `apps/server/app/platform/schema_resources.py`. Cleanup cannot change data, schema, revisions or compatibility. Escalate any such proposal separately. Defer migration planning until AI triage delivery, before supporting pilot-user data.
- Exclude generated and staged output from handwritten source counts, including `packages/contracts/openapi.json`, `packages/contracts/src/generated/`, `dist*/`, `web_build/`, `admin_build/`, `central_build/`, caches and lockfiles. Inspect these for evidence and parity. Only their generators may change them in Phase B.
- Preserve intentional gates and reserved hooks, including the empty Free Pilot AI registry. Keep repository `docs/archive/` historical and unchanged. Historical references alone do not prove current use.

## 2. Evidence required before removal

### Baseline and candidate records

At Wave 0 record the branch, full HEAD SHA, worktree status including staged and unstaged changes, hashes of changed inputs, tool versions, commands and a digest of the sorted tracked-file manifest from `git ls-files`. Record ignored/generated output and relevant untracked inputs separately. Never classify local residue as a repository deletion. If local edits make the evidence ambiguous, hold the affected candidates.

Include this evidence or an immutable reference to it in every wave report. Give each candidate a stable ID independent of line numbers. Record its path and lines, symbol or artifact, tag, live and proposed-dead callers, dependencies and caller IDs, dynamic-use checks, expected impact, estimated lines removed, approval status, validation and rollback unit. Record unresolved evidence explicitly.

### Liveness checks

1. **Python and frameworks.** Trace imports, string-loaded modules, decorators, dependency injection, lifespan and middleware, Pydantic validators and serializers, SQLAlchemy mappings/events, Alembic entry points, Protocol adapters, command history, remediation and schema registries. Include CLI commands, fixtures, pytest hooks and unittest lifecycle methods.
2. **Behavior before deletion.** Inspect initializer effects, registration imports, context managers, exceptions, validation, cleanup, positional and keyword calls, callback arity, overrides and exported signatures. Keep evaluation or signatures that carry behavior. If preserving them requires redesign, hold the candidate. Reject a sweep that recommends deleting a side-effecting unused assignment or a required unused callback parameter.
3. **Runtime routes.** Build separate inventories for local, hosted demo, managed Operator, Admin, Central and host services. Capture host, method, normalized path, handler, runtime conditions, admission policy and consumers. Inspect decorators, programmatic registration, mounts, redirects, hidden routes, gateway rules and health probes. The local export in `scripts/export_openapi.py` covers one composition. Managed admission also consumes OpenAPI in `modules/hosted_access/api/managed_business.py` under the server app.
4. **Frontend and generated dispatch.** Start from all three HTML/Vite entries, router and lazy imports, workspace exports, test and fixture entries. Trace `scripts/workflow-contracts.mjs` through generated dispatch and `packages/contracts/src/workflows.ts` to reachable consumers. A generated declaration alone cannot establish use. Resolve templated URLs, dynamic classes, data attributes, test locators and CSS variables.
5. **Operational roots.** Follow Dockerfiles, package manifests, bundled resources, systemd units, Caddy, shell wrappers, CI, deployed commands, repository `manual/` and `docs/hosting/operations/`. Include `python -m app`, host agent, backup runner, service installer, workspace diagnosis and remediation. Check supported external integrations independently of repository references.

### Classification and decisions

Assign one primary tag. Apply HOLD first when evidence is incomplete. Keep separate flags for API retirement, test loss and other required decisions even when several apply to one ID.

| Tag | Evidence and disposition |
| --- | --- |
| `HOLD` | Missing evidence, unresolved external caller, ambiguous behavior or disputed ownership. Keep live until resolved. |
| `KEEP_DYNAMIC` | Required by dynamic wiring, package policy, supported operation or intentional gate. Retain and document why. |
| `LEGACY_ARTIFACT` | Superseded tool, directory, stack or config. Require individual retirement approval and replacement/runbook evidence. |
| `TEST_ONLY_PROD` | Only tests currently exercise production code. Verify whether the behavior remains supported. Keep supported behavior and tests. Require individual approval for each obsolete behavior and associated test loss. |
| `CASCADING_DELETE` | Removable only if every dependent caller listed by ID is removed. Require explicit approval of the dependency group. |
| `SAFE_DELETE` | No live inbound references, external obligation, side effect or signature requirement. Eligible for the approved scope only. |

An endpoint with no known callers starts on HOLD. Require an explicit supported-surface decision and per-operation retirement approval before scheduling removal, regardless of tag. Compare route inventories before and after the proposed change, before regenerating contracts. Reject unexpected differences even if regeneration succeeds.

### Dependency and change control

Waves organize investigation. They do not determine deletion order. Maintain a graph of caller → dependency edges. Keep unapproved, rejected, conditional and held roots live in the authoritative graph. Use a separate hypothetical graph to show what would become unreachable if specified callers were retired.

Recompute reachability across all waves until stable, treating cycles as groups. A shared dependency stays if any retained root reaches it. Before each removal recheck the actual tree, changed inputs and inbound references against the approved baseline plus completed slices. Recompute after each slice and after any approval change. Return changed scope, caller sets and new sweep hits for renewed approval.

Remove callers first or in the same atomic change as their dependencies. Defer a Slice 4 dependency of a Slice 5 script until the script is removed. If its retirement is declined, keep the dependency. Validate this rule with a rejected parent, a shared child, an orphan cycle and a cycle with a live incoming edge.

## 3. Phase A — Read-only discovery

### Wave 0 — Establish the baseline and calibrate the tools

Use the installed virtual environment and local Node tools. Capture existing validation failures and test IDs before cleanup. Use isolated disposable environments for collection or checks with side effects. Mark unavailable checks incomplete.

| Sweep | Method and acceptance evidence |
| --- | --- |
| 0.1 Python diagnostics | Run `.venv/bin/ruff check --no-cache --select F401,F841,F811 apps/server scripts demo deploy database`. Separately review commented-out code and unreachable branches through AST control flow and manual inspection. |
| 0.2 Python graph | Scan tracked Python across server, scripts, demo, deploy and database. Resolve imports, methods, constants, registries, entry points and test consumers. Verify the behavior controls in Section 2. |
| 0.3 Route matrix | Apply the runtime inventory in Section 2. Check a hosted-only route registered with `add_api_route` and a documented external endpoint with no UI caller. Both must remain live or held. |
| 0.4 TypeScript diagnostics | Use `./node_modules/.bin/tsc --noEmit --noUnusedLocals --noUnusedParameters` per applicable project. Preserve repository compiler settings. |
| 0.5 Frontend graph | Use the installed TypeScript compiler API. Follow re-exports, aliases, side-effect imports, generated workflow edges, HTML modules and discovered tests. Check that a dispatch-only consumer survives. |
| 0.6 CSS | Inspect `apps/web/src/style.css`, `apps/web/src/admin/style.css`, `apps/web/src/central/style.css`, `packages/ui/src/components.css`, `packages/ui/src/tokens.css` and any newly tracked stylesheets. Follow CSS imports, nested `var()` fallbacks, JS-set properties, themes, specificity, source order, media queries and interaction states. Require cascade evidence across applicable states before calling an override dead. |
| 0.7 Dependencies | Map distributions to imports, extras, dynamic imports, entry points, workspace dependencies, build tools, scripts and runtime profiles. Include conditional dependencies such as `boto3` in `apps/server/app/bootstrap/api.py`. |
| 0.8 Artifacts | Inventory tracked scripts, packages, demo, deploy, database and placeholder directories. Compare packaged file lists and runbook consumers. Required hosted files are positive controls. |
| 0.9 Test roots | Collect pytest IDs explicitly for `apps/server/app`, `scripts/tests` and `demo` using `.venv/bin/python -m pytest --collect-only -q` with those paths. Enumerate every tracked Playwright config and run the installed Playwright CLI with `test --list --config <config>`. Record project, spec, test ID, skips and collection errors. Trace fixture HTML, setup/teardown and helpers. |

**Required packaging control.** Retain the hosted candidate members pinned by `apps/server/app/platform/hosted_artifacts.py`, including the component-specific entry selected by `deploy/hosted-mvp/probe.py`. Verify the dynamic import in `scripts/verify_installation.py`. If any required file is classified removable, correct the graph and rerun affected sweeps before issuing findings.

Save the baseline, control results, coverage gaps and counts in repository `docs/pending_code_review_comments/UNUSED_CODE_<YYYY-MM-DD>_W0_AUTOMATED_SWEEP_COMMENTS.txt`.

### Verification waves

| Wave | Review boundary |
| --- | --- |
| 1. Infrastructure and tooling | Deploy, scripts, database, demo, packages, configs and manifests. Check `deploy/hosted-demo/`, `database/postgres-migrations/`, tracked migration helpers, `packages/test-support/` and `apps/web/src/features/`. The planning reference has no tracked files in `database/admin-sqlite-migrations/` or `database/hosted-access-sqlite-migrations/`. Trace the Mac release bundle through VM release and cleanup scripts, `release_cleanup.py`, `release_demo.py`, `pilot0_recovery_form_upgrade.py`, `create_web_test_command_list.sh` and `web-test-commands.txt`. |
| 2. Frontend and CSS | All three apps, shared UI, workflows, routes, stylesheets, flags, hooks, exports, props and types. Record proposed caller edges for backend analysis. |
| 3. Composition and routes | Maintenance, vendors, owner management, tasks, communications, AI governance and operator. Reconcile the complete route matrix across runtime profiles. |
| 4. Financial and core domains | Finance, owner accounting, portfolio, leases, parties, tenants, inspections, files and intake. Check DTOs, services, repositories, validation and cross-module callers. |
| 5. Platform and hosted services | CLI, bootstrap, platform, hosted candidates, hosted access, host agent, hosted admin, hosted recovery, workspace and audit. Trace compatibility helpers, protocols and registry dispatch. |
| 6. Tests and support | Server tests, `scripts/tests/`, demo tests and `apps/web/{tests,tests-hosted,tests-demo,hosted-status-tests,component-tests}/`. Smoke and managed-form specs live under tests-hosted. Recovery uses component-tests. Reconcile all discovered IDs, mocks, helpers and fixtures with proposed removals. |

Save each wave under repository `docs/pending_code_review_comments/UNUSED_CODE_<YYYY-MM-DD>_W<N>_<AREA>_COMMENTS.txt` with precise file and line references. Keep retained and held evidence separate from actionable removals.

**Approval checkpoint.** Produce `UNUSED_CODE_<YYYY-MM-DD>_MASTER_SUMMARY.txt` alongside the reports. Include counts by all six tags, deduplicated LOC estimates by wave, baseline failures, unresolved owners, dependency groups, proposed route and test-ID losses, ordered removal units and per-ID decisions. Stop for approval before execution.

## 4. Phase B — Approved removal slices

The graph in Section 2 takes precedence over slice numbering. Defer dependent work to the later caller's slice when necessary. Keep each removal unit independently reversible.

| Slice | Scope and exit condition |
| --- | --- |
| 1. Mechanical cleanup | Approved imports, locals, parameters, private helpers and branches with behavior and signature checks. No public API or layout changes. |
| 2. Frontend and CSS | Approved files, components, exports, hooks, types, selectors and variables. Verify dynamic references, keyboard and responsive behavior in affected apps. |
| 3. Internal backend | Approved modules, services, schemas, protocols and adapters. Repeat backend discovery after frontend changes. Hold new candidates for approval. |
| 4. Conditional removals and tests | Approved cascades, endpoint retirements, obsolete production/test pairs and orphan fixtures/helpers. Remove tests alongside retired behavior. Verify approved route and collected-test deltas. |
| 5. Legacy artifacts and dependencies | Approved scripts, directories, configs, dependency changes, related documentation and deferred dependencies. Remove affected callers first. Validate clean builds and operational entry points. |

After every slice, record IDs, actual changes, validation, graph changes and rollback checkpoint here. Save a plain-text `*_REVIEW_RESPONSE.txt` alongside each affected report with file/line references and validation results. Stop on unexpected behavior or missing evidence. Isolate or revert the affected cleanup unit without disturbing unrelated changes.

## 5. Validation by affected boundary

Run from `application/`. Determine checks from the affected behavior, including indirect consumers, regardless of slice number. Compare with the recorded baseline. A pre-existing failure still requires disposition. Failed, skipped or unavailable required checks cannot count as a pass. Do not relax tooling or remove failing tests to qualify cleanup.

| Boundary | Required evidence |
| --- | --- |
| Python | Run `.venv/bin/ruff check <changed files>` and `.venv/bin/ruff format --check <changed files>` on surviving changed Python files. For changes under `apps/server/app/modules/` also run `.venv/bin/python scripts/check_module_complexity.py`. |
| Frontend and tooling | Run `npm run lint`, `npm run format:check` and `npm run typecheck`. Run focused behavior checks even for Slice 1. Build affected surfaces with `npm run build`, `npm run build:admin` and `npm run build:central`, covering all three for shared changes. |
| APIs and generated consumers | Diff runtime inventories first. Regenerate changed contracts via `npm run contracts:generate`, inspect the full generated diff and run `npm run contracts:check`. Check contract parity for generator or dependency changes too. |
| Tests | Repeat Wave 0 collection and compare IDs, project membership, skips and errors. Require approval for every lost test, including indirect collection changes. Run focused affected pytest and Playwright tests. Run full suites only on explicit request or when changed integration boundaries require them. |
| UI and CSS | Exercise applicable `test:web`, `test:components`, `test:managed-form`, `test:recovery`, `test:hosted`, `test:demo`, hosted-status and smoke configurations under the isolation rules below. Verify light/dark themes, mobile/desktop, focus, disabled and expanded states. |
| Persistence | Check current-store initialization, schema parity, command history and integrity. Exercise retry, rollback, backup/restore and query budgets when those boundaries change. For database schema or migration file changes update the owning dictionary, overview and schema-resources index in repository `docs/database/` together. |
| Dependencies | Regenerate npm lockfiles with npm when manifests change. Review the diff and run `npm ci` in a clean isolated checkout. Build and test against that installation. Install newly built wheels in fresh environments with only the declared dependencies and extras for each affected profile. Check dependency consistency, imports and entry points without development packages. |
| Packaging and operations | For affected release paths run focused tests under `scripts/tests/` and `apps/server/app/modules/hosted_recovery/tests/`. Build clean wheel, Operator/Admin images and host-agent bundle as applicable. Compare inventories and run installed verification and hosted probes outside the checkout without repository PYTHONPATH for each affected component. |
| Documentation | Check active docs, scripts, automation and manuals for references to every removed path, command or interface. Record replacements and operational rollback instructions. |

### Browser and deployment isolation

Before running cleanup browser tests, clear inherited target and credential settings, including `EPM_SMOKE_BASE_URL`, `EPM_SMOKE_STORAGE_STATE` and `EPM_DEMO_BASE_URL`. Supply explicit disposable endpoints, synthetic fixtures and isolated credentials. Verify resolved origin, workspace identity and readiness against the test run's allowlist. Abort on any mismatch or missing proof. Record teardown and check for leftover records even on failure. A localhost default alone does not prove isolation.

Cleanup does not authorize a live deployment. If separately authorized, follow the [post-deployment smoke design](HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md) and repository backup requirements. Run SMOKE-01 through SMOKE-05 immediately after deployment and halt on any failure. Never substitute local results for that gate.

After any UI interaction review or live browser pass, save the full results matrix, defect reproductions, endpoints, HTTP statuses, console errors and cleanup state in repository `docs/ui/`. Save the prioritized remediation plan with slices, acceptance criteria, validation matrix and results link in `docs/active/`, and link it from the active index per [AGENTS.md](../../AGENTS.md).

## 6. Decision and checkpoint record

- **Legacy artifacts** remain in discovery scope with individual retirement decisions. Current schema resources remain protected.
- **API endpoints** require runtime evidence and explicit retirement approval.
- **CSS** includes every tracked stylesheet and dynamic state verification.
- **2026-12-13** — Plan review incorporated. Discovery, removal approvals and implementation validation remain pending.
- **2026-12-14** — Phase A (Waves 0–6) read-only discovery complete at `hosted_mvp_2` HEAD `cfb0e0084612b3002033c1681b18a47876fff641` (0 baseline lint/tsc/collection failures; 4,243 pytest + 686 Playwright tests collected). Saved Wave 0–6 reports and [Master Summary](../pending_code_review_comments/UNUSED_CODE_2026-12-14_MASTER_SUMMARY.txt). Stopped at Phase A approval checkpoint before any Phase B deletions.
- **2026-12-14** — Phase B (Slices 1–5) complete for approved scope (Tier 1 `SAFE_DELETE` + safe cascades, L1–L4 including `scripts/create_web_test_command_list.sh`, and T1–T4). Exact collection deltas verified: pytest `4,243 -> 4,150` (−93 approved `hosted-demo` tests), Playwright `686 -> 685` (−1 approved `@epm/ui` component test). Ruff, `check_module_complexity.py` (`{}`), `npm run check`, `npm run contracts:check`, all 3 Vite builds, focused Playwright component tests (6/6), and focused backend suites passed. Saved [Phase B review response](../pending_code_review_comments/UNUSED_CODE_2026-12-14_MASTER_SUMMARY_REVIEW_RESPONSE.txt) and [Retained & Held Findings](../pending_code_review_comments/UNUSED_CODE_2026-12-14_RETAINED_FINDINGS.txt) (covering T5, T6, 19 held HTTP routes, `W4-H01`, `W2-018`, and all `KEEP_DYNAMIC` groups).
- **2026-12-14 (Follow-up Slice 6)** — Retired all 17 approved held OpenAPI routes (`W3-HOLD-001..007`, `W4-H02..H11`) plus `W4-H01` (`IntakeService.set_integrity`), along with orphaned service/UoW/DTO cascades and orphaned tests; regenerated OpenAPI & TypeScript contracts (`npm run contracts:generate`). Verified `ruff check`, `ruff format --check`, `check_module_complexity.py` (`{}`), `npm run check`, `npm run contracts:check`, `npm run build`, and focused backend tests. Updated [Phase B review response](../pending_code_review_comments/UNUSED_CODE_2026-12-14_MASTER_SUMMARY_REVIEW_RESPONSE.txt) and [Retained & Held Findings](../pending_code_review_comments/UNUSED_CODE_2026-12-14_RETAINED_FINDINGS.txt) (2 hidden Wave 5 routes and `W2-018` remain on hold).
