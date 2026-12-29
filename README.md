# Easy Property Management

Easy Property Management (Stedana) is a hosted-first, AI-assisted application for independent landlords and managers with roughly 1–50 rentable spaces. The MVP supports US properties, property-local dates in US IANA time zones, and USD monetary workflows.

Each hosted customer runs in a dedicated, isolated hosted Operator container with private SQLite storage, managed identity, Admin provisioning, and off-host encrypted recovery. Commercial use is hosted only. Local operation supports development, testing and synthetic demos. See the [AI design](docs/active/ai/README.md) and future [independent read-only recovery](docs/active/SUB-011_DESIGN.md).

Delivered workflows cover portfolio and people, leases and inspections, maintenance, money, communications, Tasks, retained evidence, and live Home aggregation. Optional AI governance is implemented; available AI actions depend on registered capabilities. See the [feature backlog](docs/FEATURE_BACKLOG.md) for delivery status and planned integrations.

## Immediate delivery

The [backlog](docs/FEATURE_BACKLOG.md#now--hosted-mvp-then-tenant-and-owner-portals) schedules HOSTED-001, followed by tenant PORTAL-001 and owner PORTAL-002. **Pilot 0 (`H01–H06`) is LIVE / GO**, **`H07` automated Add Operator** is deployed on Pilot 0 (live `SMOKE-01`–`SMOKE-05` verification and live transactional email remain open gates), and **`STORAGE-001`** (Cloudflare R2 evidence storage + quota retirement) plus **`H08` (`SUB-001`–`SUB-003`)** (unit-based subscription foundation) are implemented and locally verified pending live rollout and hosted qualification. Remaining `H08` (`SUB-004`–`SUB-008`) and `H09–H12` slices stay gated on the 4-week Pilot 0 repeat-use evaluation (see [hosted delivery plan](docs/hosting/design/mvp/delivery-plan.md#implementation-slices) and [hosting hub](docs/hosting/README.md)).

The first release milestone is **Pilot 0 (`H01–H06` + `H07`)**: invited operators within qualified capacity, unlimited-unit Pilot workspaces, automated Add Operator provisioning, nightly verified off-host backups, and rehearsed self-service restore. Containers stay running with one announced maintenance window, and manual operational time and gross cost are tracked. No Stripe, idle-wake automation, or per-operator update scheduling in Pilot 0.

Delivered locally and queued for hosted rollout: Cloudflare R2 evidence storage with fair-use limits (`STORAGE-001`, [design](docs/hosting/design/mvp/r2-evidence-storage.md) · [checkpoint](docs/hosting/design/mvp/storage-001-checkpoint.md)) and unit-based subscriptions (`SUB-001`–`SUB-003`, [workspace subscriptions](docs/hosting/design/mvp/workspace-subscriptions.md)). Later slices add commercial subscription controls (`SUB-004`–`SUB-008`), a shared commercial recovery target, Stripe operator billing (`H09`), independent updates (`H10`), and Trial idle-wake (`H11`). Tenant and owner portals then add scoped rent, late-fee explanations, lease terms, and payments; tenants report issues, and owners report concerns and view reports. [Portal delivery](docs/active/PORTALS_IMPLEMENTATION_PLAN.md) reuses [GA lease late fees](docs/modules/late-fees.md) and PAY-001/002 for payment execution.

All four portals (Admin, Operator, Tenant, Owner) are **hosted-only in production** and support local development and testing. Local development support does not make unimplemented portals available to customers. See the [deployment matrix](docs/hosting/design/mvp/scope.md#development-and-production-deployment-boundary).

## Start here

| Your goal | Read |
| --- | --- |
| Operate or deploy the hosted platform | [Hosting hub](docs/hosting/README.md) and [operations handbook](docs/hosting/operations/README.md) |
| Implement the hosted MVP | [Hosted delivery plan](docs/hosting/design/mvp/delivery-plan.md), [acceptance register](docs/hosting/qualification/HOSTED_MVP_ACCEPTANCE.md) |
| Develop or build from this checkout | Continue below, then use the [developer documentation](docs/README.md) |
| Explore synthetic data | [Demo workspace](docs/development/demo-workspace.md) |
| Use operator workflows | [Operator manual](manual/README.md) |

The application uses React, Vite and TypeScript in the browser, with Python, FastAPI, SQLAlchemy, Alembic and SQLite on the server. [Hosted Live Architecture](docs/hosting/ARCHITECTURE.md) and [Hosted MVP design](docs/hosting/design/HOSTED_MVP_DESIGN.md) specify the hosted-first platform with dedicated containers, private SQLite, and off-host encrypted recovery; PostgreSQL is not a hosting prerequisite. [Application architecture](docs/ARCHITECTURE.md) describes module boundaries, the workspace foundation, AI governance, and the shared business core.

## Repository layout

```text
manual/                         Operator setup, task guides and troubleshooting
docs/                           Architecture, module guides, active work and archives
biz/                            Live stedana.com static landing page and GTM docs
application/
  apps/server/                  FastAPI modules and backend tests
  apps/web/                     React workflows (Operator, Admin, Central) and browser tests
  packages/                     Shared UI, generated API contracts and test support
  database/                     Greenfield Alembic schema baselines (business + hosted stores)
  deploy/                       Hosted Docker/GCP/Cloudflare Worker tooling, local-test harness & Google Forms scripts
  scripts/                      Development, build, quality-gate and deployment helpers
  demo/                         Synthetic portfolio and demo tooling
```

Current behavior is documented in the [module and UI guides](docs/README.md#current-modules). [Active designs](docs/active/README.md) describe remaining work; the [document inventory](docs/DOCUMENT_INVENTORY.md) maps historical designs to current references. See the [synthetic demo workspace guide](docs/development/demo-workspace.md) for a runnable example.

## Prepare a development checkout

Prerequisites: Python 3.14 or newer, Node.js 22.13 or newer with npm, and `uv` on PATH for wheel packaging. From the repository root:

```bash
cd application
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
npm ci
```

Keep this Python environment active for the commands below. Build and test tooling uses `application/.venv/bin/python` by default. The `dev` extra pins FastAPI and Pydantic to reproduce the checked-in OpenAPI contract. For an existing checkout with an interpreter override, run `unset EPM_PYTHON` to use the project default.

<a id="local-workspace-foundation"></a>

### Hosted container development versus Linux qualification

Use Docker Desktop on the Mac for routine hosted-container development; the native
Python/Vite Operator workflow below remains supported. Hosted build/launch tooling
lives under `application/deploy/hosted-mvp/` (including the local Docker hosted
fault/state harness in `local-test/` and the Cloudflare R2 Evidence Worker in
`cloudflare/evidence-worker/`).

Keep the separate Lima `epm-quota-test` VM for native Linux quota/sandbox/host-agent
and reboot tests, stopped when unused. Preserve its baseline before installing Docker
or changing its environment, and requalify the new setup. Docker Desktop integration
tests do not establish native quota or Google Cloud acceptance. See the [environment
and qualification guide](docs/hosting/operations/local-dev-and-qualification.md).

### Configure and initialize a local development workspace

Application code lives in Git; local development and demo workspace data belongs in an external directory. Copy the configuration template and edit its paths:

```bash
cp -n config.example.json config.local.json
```

Set `localWorkspacePath` to the chosen external data directory and `backupDestinationPath` to a separate supported backup destination. `config.local.json` is Git-ignored and machine-specific; `config.example.json` is a tracked template containing fake paths.

For a **new workspace**, explicitly initialize it:

```bash
python -m app initialize-workspace
python -m app workspace-status
```

Initialization creates `workspace.json` and the `database/`, `files/`, `exports/` and `backups/` directories using the current Alembic baseline. It rejects paths inside the checkout and does not overwrite a nonempty folder without a valid manifest. This greenfield build accepts only the latest workspace and archive formats. For existing records, follow the [restore procedure](manual/data-and-recovery.md#restore-a-backup) instead of initializing over them.

Never commit live configuration, databases, attachments, backups, exports or credentials. The [synthetic demo](docs/development/demo-workspace.md) uses separate configuration and generates its data outside the repository.

### Run with Vite during development

From `application/`, start FastAPI:

```bash
python -m app serve --development-origin http://127.0.0.1:5173
```

In another terminal, run `npm run dev` from `application/` and open **http://127.0.0.1:5173/home**. Vite binds to loopback and proxies relative `/api` requests to FastAPI on port 8000. The explicit development origin is for this setup only.

## Production build and packaging instructions

The release wheel combines Python modules with the compiled React frontend under `app/web_build`. The build uses a temporary staging tree; it does not place frontend assets into the running checkout or open an operator workspace.

**The wheel alone is not a standalone installer.** Workspace initialization and validation also require matching `alembic.ini` and `database/sqlite-migrations` resources, which the wheel currently omits. Use the checkout-based run instructions below, or follow the [VM deployment guide](manual/deployment.md) to install a wheel with its matching schema-resource bundle.

### Build the combined wheel

After preparing the Python environment above, run from the repository root:

```bash
./application/scripts/build_wheel.sh --install-deps
```

Omit `--install-deps` for subsequent builds when npm dependencies are already installed. The script works from any directory, runs frontend lint/format/type and generated-contract checks, builds React, packages the wheel, and verifies its entry point, public assets and archive integrity. It prints the artifact's absolute path under `application/dist/`.

The script uses `application/.venv/bin/python`. For an explicit override, set `EPM_PYTHON` to the absolute path of a prepared interpreter. Run `./application/scripts/build_wheel.sh --help` for options.

For the equivalent manual build, run from `application/` with dependencies installed:

```bash
npm run check
npm run package:web
```

`package:web` validates generated contracts, builds Vite into `apps/web/dist`, and packages the approved assets with Python. Only `index.html` and declared JS/CSS/image/font assets ship; source maps, environment files, symlinks and workspace content are excluded. `npm run build` alone builds the frontend without creating a wheel.

Packaging uses `uv build --offline`, so `setuptools>=68` must be cached. If the build reports an uncached dependency, run `uv build --wheel` once from `application/` with network access, then rerun the combined build. Distribute the final wheel from the combined build.

To inspect it without starting the application:

```bash
python -m zipfile -l dist/easy_property_management-0.1.0-py3-none-any.whl
```

The filename follows the version in `application/pyproject.toml`. Check for `app/web_build/index.html` and `app/web_build/assets/`; an editable Python install does not automatically include them.

### Run compiled assets from the checkout

After building, stop any running server and stage the validated frontend. From `application/`, with the configured project environment active:

```bash
python scripts/stage_frontend.py
python -m app --config "$PWD/config.local.json" workspace-status
python -m app --config "$PWD/config.local.json" serve --port 8000
```

Open **http://127.0.0.1:8000/home**. FastAPI serves the UI and API together; Node and Vite are not needed while serving. Restage assets and restart after each frontend release. Generated `web_build` files remain outside Git.

Without an installed compiled build, eligible HTML routes return `503 web_build_unavailable`; API routes and documentation remain available. SPA fallback accepts only registered routes and GET/HEAD requests accepting HTML. Unknown API routes and missing assets do not return the entry page. See [frontend architecture](docs/ui/frontend-architecture.md) for delivery, caching and CSP details.

## Validation and tests

Run checks from `application/`:

```bash
npm run check
npm run contracts:check
```

`check` runs lint, formatting and complete frontend type checking, including generated contracts. `contracts:generate` updates the committed OpenAPI snapshot and TypeScript types; `contracts:check` verifies reproducibility without opening a workspace or connecting to SQLite.

Run focused tests for the changed workflow. For example:

```bash
python -m pytest apps/server/app/modules/tasks/tests/test_tasks.py
npm run test:components
npm run test:recovery
npx playwright install chromium
npm run package:web
npm run test:web -- apps/web/tests/home-layout.spec.ts
```

Packaged browser tests start local FastAPI servers on ports 18744/18745 with disposable workspaces and the wheel's extracted assets. `npm run test:web` without a selector runs all browser suites. For backend module complexity checks run `.venv/bin/python scripts/check_module_complexity.py`, and for offline read-only workspace snapshot audits run `.venv/bin/python -m app.workspace_audit <workspace-or-sqlite-path>`. See [running tests](docs/development/running-tests.md), [code-quality requirements](docs/CODE_QUALITY.md), and [browser validation](docs/ui/validation.md).

### Demo end-to-end tests (Playwright)

The seeded demo workspace has its own read-only Playwright suite covering the main workspaces (properties, owners, tenants, leasing, money, maintenance, providers, home) against a locally served demo server on `http://127.0.0.1:8001`. The suite never submits workflows, so seeded records stay intact for `demo/verify.py`.

Run from `application/` after seeding and serving the demo workspace:

```bash
.venv/bin/python demo/seed.py --workspace "$HOME/Desktop/Property-Management-Data/synthetic-demo"
.venv/bin/python demo/serve.py
npm run test:demo
```

See [demo Playwright tests](docs/development/demo-browser-tests.md) for prerequisites, the full suite list, and conventions.

## Local development HTTP transport

In local development and demo mode, `python -m app serve` binds only to `127.0.0.1:8000`; `--port` selects another port. Production hosted deployments run behind the Cloudflare Tunnel + Caddy gateway with registered subdomains and managed identity (see [Hosted Live Architecture](docs/hosting/ARCHITECTURE.md)). Local browser requests use the same origin. Null/foreign origins and non-loopback Host headers are rejected before route handling; forwarded headers are not trusted. Development can explicitly allow an exact loopback frontend origin with the repeatable `--development-origin` flag.

CLI HTTP mutations without an Origin header require `X-EPM-Local-Client: 1` and no browser Fetch Metadata/Referer headers. This public intent marker is not authentication and cannot override an invalid Origin. Browser clients use relative API paths without the marker; ordinary CLI reads need none. Direct application CLI commands are unaffected. See [local transport and security](docs/platform/security-and-audit.md) for the full contract.

## Backups and managed file storage

Production hosted workspaces use unattended off-host encrypted backups to Cloudflare R2 with GCP Cloud KMS envelope encryption and operator-authorized self-service restore (see [Backup, restore and maintenance](docs/hosting/operations/backup-restore-and-maintenance.md)).

### Portable encrypted backup and restore (dev/export CLI)

From `application/`, with the configured environment active:

```bash
python -m app configure-backup-destination /absolute/path/to/encrypted-backups
python -m app backup
python -m app export /absolute/path/to/portable-export
python -m app validate-archive /absolute/path/to/archive.epm-backup
python -m app restore /absolute/path/to/archive.epm-backup /absolute/path/to/new-workspace
```

Backup destinations must support atomic hard-link publication; unsupported destinations, including many FAT/exFAT volumes, are rejected. Backups and exports prompt for a passphrase of at least 12 characters, use authenticated encryption, and are validated before publication. Restore requires a new or empty external destination and leaves the configured live workspace unchanged.

Optional automatic daily backups are enabled with `python -m app enable-automatic-backups`; after explicit opt-in, the passphrase is stored in the operating-system credential store. Detailed backup, restore and relocation steps belong to [data protection and recovery](manual/data-and-recovery.md).

### Managed file storage

- **Local / demo workspaces** store managed photos, attachments, and evidence files locally under `files/managed/<sha256>` (`fileStorageProvider: "local"`, 50 MiB limit).
- **Hosted workspaces (`STORAGE-001`, implemented and locally verified, pending live GCP/Cloudflare Worker rollout)** store evidence blobs encrypted in Cloudflare R2 (`epm-evidence`) using container-side chunked `AES-256-GCM` (`epm-evidence-cse-v1`), `epm-blob-proxy` / `epm-r2-cred-issuer`, the Create-Only Evidence Worker, fair-use category upload limits (25 MB email, 50 MB images/documents/audio, 100 MB video), `Range` media playback, and reference-only R2 backups. AWS S3 file storage is not supported. See the [Files guide](docs/modules/files.md) for integrity and verification behavior.
