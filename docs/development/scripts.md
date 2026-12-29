# Application scripts

Reference for executable scripts and helpers in `application/scripts/`. Run examples
from **`application/`**, unless noted otherwise. Prefer the npm entry points when
available. Generated command lists and other non-script files are omitted.

For the complete setup workflow, use the [installation manual](../../manual/installation.md)
or [wheel deployment manual](../../manual/deployment.md). For application behavior,
use the [operator manual](../../manual/README.md) and [module guides](../README.md#current-modules).

## Environment

- Prepare the project Python environment and Node dependencies first. These scripts
  do not install backend dependencies automatically.
- Frontend tooling requires Node.js **22.13 or newer** with npm. Wheel packaging
  also requires `uv` on PATH and cached Python build requirements.
- `python.mjs`, `generate-contracts.mjs` and `build_wheel.sh` default to
  `application/.venv/bin/python`. For an explicit override, set `EPM_PYTHON`
  to the absolute path of a prepared interpreter.
- For installed-wheel helpers, use the **installed release's interpreter**, not
  the checkout Python launcher. Replace `/absolute/path/...` examples with actual
  paths; keep workspaces and recovery archives outside the checkout.

## Build and frontend delivery

### `build_wheel.sh`

[Source](../../application/scripts/build_wheel.sh). Runs frontend lint/format/type and contract checks,
builds the frontend, packages Python and public assets, and verifies the resulting
wheel in `dist/`.

```bash
bash scripts/build_wheel.sh
bash scripts/build_wheel.sh --install-deps
bash scripts/build_wheel.sh --help
```

`--install-deps` runs `npm ci` first. The script locates `application/` itself and
can be called from the repository root as `bash application/scripts/build_wheel.sh`.
Packaging uses `uv --offline`; the build cache must be prepared. A deployment also
needs [matching schema resources](../../manual/deployment.md#release-contents-required-before-deployment).

### `package_web.py`

[Source](../../application/scripts/package_web.py). Packages an existing `apps/web/dist` build with the
backend in a temporary source tree, writing the wheel to `dist/`. It validates
public asset types and rejects symlinks/unexpected files; tests are excluded.

```bash
npm run package:web
# Packaging only, after npm run build:
node scripts/python.mjs scripts/package_web.py
```

The npm command builds first. The Python script only packages; it does not install
the wheel, stage checkout assets or initialize a workspace.

### `stage_frontend.py`

[Source](../../application/scripts/stage_frontend.py). Replaces generated `apps/server/app/web_build` with
validated assets from `apps/web/dist`, preparing the replacement before switching.
Stop the checkout server first.

```bash
npm run build
node scripts/python.mjs scripts/stage_frontend.py
```

Use this for [checkout-based serving](../../manual/installation.md), not release installation.

## Installation and workspace selection

### Declarative host release CLI (`epm-ctl`) & release builder (`build_hosted_release.py`)

[CLI wrapper](../../application/scripts/epm-ctl) · [Driver](../../application/scripts/epm_ctl.py) · [Release builder](../../application/scripts/build_hosted_release.py) · [Operations & cutover runbook](../hosting/operations/epm-ctl-runbook.md).
Declarative, idempotent host release and configuration reconciler for hosted GCE targets (`application/deploy/hosts/{candidate,pilot0}.json`). Verifies GCP VM instance ID and `/srv/epm/data` disk UUID, enforces exclusive `/run/epm/reconcile.lock`, requires fresh verified off-host backups before any Admin or Operator restart, stages immutable `/opt/epm/releases/<tag>` bundles with atomic `current` symlink activation, renders systemd units with conditional `daemon-reload`, gates cohort rollout on `SMOKE-01`–`SMOKE-05`, and appends `0600` JSONL audit records to `/var/lib/epm/release-history.jsonl`.

```bash
application/scripts/epm-ctl inspect --target pilot0
application/scripts/epm-ctl plan --target pilot0 --release release-<tag>.json
application/scripts/epm-ctl apply --target pilot0 --release release-<tag>.json --smoke-storage-state /path/to/state.json
application/scripts/epm-ctl verify --target pilot0
application/scripts/epm-ctl rollback --target pilot0
application/scripts/epm-ctl cleanup --target pilot0 [--apply]
```

### Pilot 0 GCP live rollout wizard (legacy break-glass)

[Source](../../application/scripts/epm-pilot0-rollout.sh). Guided macOS wizard implementing
[pilot0-release-rollout.md](../hosting/operations/pilot0-release-rollout.md) for `epm-h02-host`
(`stedana.com`) over IAP. The runbook specifies when the wizard can be used and when shared identity or
schema changes require a manual rollout. Use `inspect` for a read-only host check.
The wizard also provides `smoke`, `rollback` and `cleanup`.

```bash
bash application/scripts/epm-pilot0-rollout.sh [rollout|inspect|smoke|rollback|cleanup]
bash application/scripts/epm-pilot0-rollout.sh --help
```

Persists non-secret defaults and pre-rollout snapshots under
`~/Library/Application Support/EPM/pilot0-rollout/`. Run interactively on macOS.

### Hosted zero-operator redeploy wizard

[Source](../../application/scripts/epm-hosted-redeploy.sh). Interactive macOS wizard implementing
[hosted-redeploy.md](../hosting/operations/hosted-redeploy.md) for `--target candidate` (`epmdemo.xyz`)
or `--target pilot0` (`stedana.com`). Syncs venv/schemas, preserves `control_meta`/`admin_principals`/`qualified_releases`/`workspace_policies`, wipes operators and R2 recovery bucket, seeds fresh `admin.sqlite`, updates `EPM_ADMIN_IMAGE_SHA`, and cleans obsolete release images.

```bash
bash application/scripts/epm-hosted-redeploy.sh --target candidate|pilot0 [inspect]
```

### Additional hosted operations, quality & test helpers

- [`epm-pilot0-release-cleanup.sh`](../../application/scripts/epm-pilot0-release-cleanup.sh) & [`pilot0_release_cleanup.py`](../../application/scripts/pilot0_release_cleanup.py) — Conservative Pilot 0 host release, Docker image, and staging cleanup wizard/helper.
- [`epm-pilot0-transfer-email.sh`](../../application/scripts/epm-pilot0-transfer-email.sh) — Transfers a Pilot 0 Operator workspace on `epm-h02-host` (`stedana.com`) to a new Gmail while preserving business data/workspace IDs.
- [`epm-pilot0-download-db.sh`](../../application/scripts/epm-pilot0-download-db.sh) — Downloads a consistent SQLite snapshot of a hosted Pilot 0 Operator database over IAP SSH/SCP for consented troubleshooting.
- [`h07_preflight.py`](../../application/scripts/h07_preflight.py) — Read-only Pilot 0 host preflight checker (run with host Python 3.14).
- [`hosted_package.py`](../../application/scripts/hosted_package.py) — Prepares allowlisted hosted component build contexts (`admin`, `operator`, `central`, `host_agent`) paired with `npm run build:admin` and `npm run build:central`.
- [`check_module_complexity.py`](../../application/scripts/check_module_complexity.py) — Zero-tolerance `C901`/`PLR0912`/`PLR0913`/`PLR0915` gate for `apps/server/app/modules/` (required by `AGENTS.md`).
- [`hosted_status_smoke_server.py`](../../application/scripts/hosted_status_smoke_server.py), [`managed_form_server.py`](../../application/scripts/managed_form_server.py), and [`list_web_tests.mjs`](../../application/scripts/list_web_tests.mjs) — Local Playwright status/managed-form test servers and web spec listing helper.

### Hosted H07 add-operator wizard (without live email)

[Source](../../application/scripts/epm-hosted-add-operator.sh).
5-stage interactive wizard for H07 Admin **Add operator** on either `epm-h07-candidate` (`--target candidate`, default) or Pilot 0 `epm-h02-host` (`--target pilot0`) with live transactional email disabled. Verifies VM instance ID and `/srv/epm/data` disk UUID over IAP SSH, checks/verifies H07 onboarding services (read-only by default on `pilot0`; pass `--sync-services` to deploy updates), verifies a clean off-host Admin control recovery point before restarting Admin on `pilot0`, allowlists the invited Gmail address in `qualification.json`, polls `admin.sqlite` provisioning progress, and prints the one-time local-inbox claim URL.

```bash
bash application/scripts/epm-hosted-add-operator.sh --target candidate
bash application/scripts/epm-hosted-add-operator.sh --target pilot0
bash application/scripts/epm-hosted-add-operator.sh --help
```

*(The older H06 manual `epm-pilot0-add-operator.sh` wizard has been retired in favor of `epm-hosted-add-operator.sh --target pilot0`.)*

### `stage_schema_resources.py`

[Source](../../application/scripts/stage_schema_resources.py). Stages a matching release's `alembic.ini` and
complete `database/sqlite-migrations` tree beside the installed application.

```bash
/absolute/path/to/release/venv/bin/python scripts/stage_schema_resources.py \
  /absolute/path/to/release/schema-resources
```

Requires the application inside a dedicated virtual environment. Rejects symlinks
and existing resource destinations; use a fresh environment for a new release.
See [wheel deployment](../../manual/deployment.md).

### `verify_installation.py`

[Source](../../application/scripts/verify_installation.py). Verifies installed frontend assets and schema
discovery, then prints package version, module location and schema revision.

```bash
/absolute/path/to/release/venv/bin/python scripts/verify_installation.py
```

Run after installation and schema staging. It does not open a workspace or replace
browser, retained-data or restore acceptance. See the [Workspace guide](../modules/workspace.md).

### `configure_workspace.py`

[Source](../../application/scripts/configure_workspace.py). Creates a private locator with `localWorkspacePath`
and `fileStorageProvider: local`. Requires absolute paths and refuses to overwrite
an existing locator; missing configuration parent directories are created privately.

```bash
python scripts/configure_workspace.py \
  --config /absolute/path/to/config.json \
  --workspace /absolute/path/to/workspace
```

It does not initialize or restore data. Follow with the appropriate application
`workspace-status`, `initialize-workspace` or `restore` command. See
[data and recovery](../../manual/data-and-recovery.md) and [Workspace](../modules/workspace.md).

## Contracts and type checking

### `generate-contracts.mjs`

[Source](../../application/scripts/generate-contracts.mjs). Generates the composed OpenAPI snapshot,
TypeScript API types, browser workflow definitions and dispatch adapter.

```bash
npm run contracts:generate
npm run contracts:check
```

Writes `packages/contracts/openapi.json` and the generated `schema.ts`,
`workflows.json` and `workflow-dispatch.ts` under `packages/contracts/src/generated/`.
`--check` (the second npm command) compares existing files without rewriting them;
missing/stale output fails. Generation does not initialize a workspace or open SQLite.

### `export_openapi.py`

[Source](../../application/scripts/export_openapi.py). Prints sorted OpenAPI JSON to stdout and checks unique
operation IDs. A temporary locator and connection guard prevent workspace creation
or SQLite access. Normally called by the contract generator.

```bash
node scripts/python.mjs scripts/export_openapi.py
```

Redirect stdout to a chosen file if needed. See the [Operator contract](../modules/operator.md)
for browser-command/recovery composition.

### `workflow-contracts.mjs`

[Source](../../application/scripts/workflow-contracts.mjs). **Imported helper; no standalone CLI.** Exports
`workflowDefinitions`, `workflowContracts(openapi)` and `workflowDispatch(openapi)`.
It derives forms and dispatch source from OpenAPI, validates registered recovery
contracts and adapts browser-facing fields. It does not write files itself.

After changing its allowlist or mappings, run **`npm run contracts:generate`**.
Check the [Operator guide](../modules/operator.md) and the owning
[module contract](../README.md#current-modules) when adding workflows.

### `typecheck.mjs`

[Source](../../application/scripts/typecheck.mjs). Checks the complete frontend project configured by
`tsconfig.json`, including generated contracts, using the TypeScript compiler API.
Reports diagnostics without emitting build files; an empty source set fails.

```bash
npm run typecheck
```

## Browser acceptance and fixtures

The fixture servers below contain synthetic identities, clocks or test-control
routes. Use disposable data only; **never deploy them as product servers**.
Tests using packaged assets require the current combined wheel:

```bash
npm run package:web
```

### `web_acceptance.mjs`

[Source](../../application/scripts/web_acceptance.mjs). Runs Playwright web acceptance, stopping on failure.
Without arguments, sorted web spec files run in separate Playwright invocations,
giving unrelated suites fresh disposable server/workspace state. With arguments,
the entire selection is forwarded to one invocation.

```bash
npm run test:web -- apps/web/tests/work.spec.ts
npm run test:web -- apps/web/tests/work.spec.ts --grep "Task creation"
# All web acceptance suites:
npm run test:web
```

Prefer focused suites during development. Separate component, hosted, recovery and
demo configurations are not included. See [web configuration](../../application/playwright.config.ts).

### `web_smoke_server.py`

[Source](../../application/scripts/web_smoke_server.py). Serves the checkout backend and the current wheel's
exact frontend assets over loopback HTTP. Asset bytes must match `apps/web/dist`.
Includes test-only lease-clock and historical-owner fixtures.

```bash
node scripts/python.mjs scripts/web_smoke_server.py --port 18744 --state ready
node scripts/python.mjs scripts/web_smoke_server.py --port 18745 --state unavailable
# Keep fixture state in an existing disposable directory:
node scripts/python.mjs scripts/web_smoke_server.py \
  --port 18744 --state ready --directory /absolute/path/to/disposable-fixture
```

Without `--directory`, a temporary fixture is cleaned on exit. With it, an existing
`config.json` is reused and fixture state remains. Never select operator data.
Normally started by [web](../../application/playwright.config.ts) or [recovery](../../application/playwright.recovery.config.ts)
Playwright configuration.

### `web_acceptance_restore.py`

[Source](../../application/scripts/web_acceptance_restore.py). Backs up an existing browser fixture with the
production encrypted archive service, restores into a new `restored` destination,
and rewrites the fixture locator to select it.

```bash
node scripts/python.mjs scripts/web_acceptance_restore.py \
  /absolute/path/to/disposable-fixture
```

Requires an initialized fixture with `config.json`. Stop its server first. It writes
an archive and restored data and changes the locator. Use a fresh disposable
fixture to avoid existing-destination collisions; its fixed passphrase is test-only.
See [restart/restore tests](../../application/apps/web/tests/restart-restore.spec.ts),
[Workspace](../modules/workspace.md) and [Audit](../modules/audit.md).

## Shared Python launcher

### `python.mjs`

[Source](../../application/scripts/python.mjs). Forwards arguments and exit status to the selected project
Python, setting the working directory to `application/` and `PYTHONPATH` to
`apps/server`. Use it for checkout tooling that imports `app`.

```bash
node scripts/python.mjs scripts/export_openapi.py
```

Use the release interpreter directly for installed-wheel staging/verification.
