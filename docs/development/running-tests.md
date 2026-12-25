# Running Tests Runbook

Run all commands from **`application/`** unless noted otherwise.

> **Default policy ([AGENTS.md](../../AGENTS.md#testing)):** Run focused tests by default during development. Run the full test suites when explicitly requested or when a changed integration boundary requires full validation.

---

## 1. Lint, Formatting, Typecheck & Contracts

```bash
# Frontend lint, Prettier check, and full TypeScript check (including generated contracts)
npm run check

# Verify checked-in OpenAPI + TypeScript contracts are in sync
npm run contracts:check
```

For changed Python files:

```bash
.venv/bin/ruff check <changed-python-files>
.venv/bin/ruff format --check <changed-python-files>

# Required for changes under apps/server/app/modules/:
.venv/bin/python scripts/check_module_complexity.py
```

---

## 2. Backend Tests (`pytest`)

Always invoke pytest via `.venv/bin/python -m pytest` (not `.venv/bin/pytest` directly). Because [pyproject.toml](../../application/pyproject.toml#L54) sets `--import-mode=importlib`, running `.venv/bin/pytest` directly omits `application/` from `sys.path` and fails to import `scripts.hosted_package` in hosted artifact/access tests.

```bash
# Full server backend suite (testpaths = ["apps/server/app"])
.venv/bin/python -m pytest

# Script and demo test suites (not included in bare pytest due to testpaths)
.venv/bin/python -m pytest scripts/tests demo/test_demo.py

# Focused module or file
.venv/bin/python -m pytest apps/server/app/modules/tasks/tests/test_tasks.py

# Offline read-only workspace snapshot audit
.venv/bin/python -m app.workspace_audit /path/to/workspace-or-snapshot.sqlite

# Discovery only (no tests executed)
.venv/bin/python -m pytest --collect-only -q
```

---

## 3. Browser Tests (`Playwright`)

Install Chromium once per machine:

```bash
npx playwright install chromium
```

### Standard Local Suites

| Suite | Config | Command | Notes |
| --- | --- | --- | --- |
| Packaged app E2E | [playwright.config.ts](../../application/playwright.config.ts) | `npm run package:web && npm run test:web` | Rebuilds wheel assets first (`package:web` required when frontend or backend routes changed). Supports focused args: `npm run test:web -- apps/web/tests/<spec>.spec.ts --grep '<case>'`. |
| Shared components | [playwright.components.config.ts](../../application/playwright.components.config.ts) | `npm run test:components` | Vite-backed component harness. |
| Recovery integration | [playwright.recovery.config.ts](../../application/playwright.recovery.config.ts) | `npm run test:recovery` | Vite + disposable backend for autosave/conflict/recovery flows. |
| Hosted unavailable status | [playwright.hosted-status.config.ts](../../application/playwright.hosted-status.config.ts) | `npx playwright test --config playwright.hosted-status.config.ts` | Status/unavailable page checks via `hosted_status_smoke_server.py`. |
| Managed form | [playwright.managed-form.config.ts](../../application/playwright.managed-form.config.ts) | `npm run test:managed-form` | Multi-tab/takeover form harness via `managed_form_server.py`. |

### Focused `test:web` Runs

[web_acceptance.mjs](../../application/scripts/web_acceptance.mjs) forwards all arguments after `--` directly to `playwright test`. When run with no arguments, it executes each `apps/web/tests/*.spec.ts` file in its own Playwright process with a fresh disposable workspace.

```bash
# Single spec file
npm run test:web -- apps/web/tests/money.spec.ts

# Single test by title (-g / --grep)
npm run test:web -- apps/web/tests/money.spec.ts -g "future check queue filters preserve eligibility"

# Single test by line number
npm run test:web -- apps/web/tests/money.spec.ts:5431

# Full suite (each spec file gets a fresh disposable workspace)
npm run test:web
```

> **Note:** Filtering to a single test runs against a fresh workspace, which may skip pagination paths that only trigger when earlier tests in the same spec populate >50 records. Run the full spec file to exercise those paths.

### Seeded Demo Suite (Separate Server)

Runs read-only checks against a seeded synthetic demo server on `http://127.0.0.1:8001` (see [demo-browser-tests.md](demo-browser-tests.md)):

```bash
# Terminal 1: seed and serve
.venv/bin/python demo/seed.py --workspace "$HOME/Desktop/Property-Management-Data/synthetic-demo"
.venv/bin/python demo/serve.py

# Terminal 2: run demo Playwright suite
npm run test:demo
```

### Post-Deploy Canary Smoke Suite (Mutating)

Targets a live/local Operator instance at `EPM_SMOKE_BASE_URL` (default `http://localhost:18802`). **Do not** run against a production operator workspace without authorization; use the local Docker test container or a designated canary target ([HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md](../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)).

```bash
# Optional: start/reset local Docker test Operator on :18802
docker compose -f deploy/hosted-mvp/local-test/compose.yaml down -v
docker compose -f deploy/hosted-mvp/local-test/compose.yaml up -d --build operator

# Run SMOKE-01..SMOKE-05
npm run test:smoke
```

### Discovery Only (All Playwright Suites)

See [validation.md](../ui/validation.md#discovery-and-focused-execution) for `--list` commands and current test counts across all 7 configurations.

---

## 4. Complete Local Full-Run Sequence

To run all standard local checks and non-demo Playwright suites end to end from `application/`:

```bash
npm run check
npm run contracts:check
.venv/bin/python -m pytest
npm run package:web
npm run test:web
npm run test:components
npm run test:recovery
npm run test:managed-form
npx playwright test --config playwright.hosted-status.config.ts
```
