# Local Development, Lima Native Lab & GCP Qualification

Mac Docker Desktop (emulated AMD64), native ARM64 Lima, and native AMD64 GCP (`epm-h02-host`) are separate evidence scopes. Always use synthetic data only for qualification, retain raw logs outside Git, and never patch a tested snapshot in place.

---

## 1. Local Pre-Release Validation Gates

Run from `application/`:

```bash
# Frontend lint, format, typecheck & Playwright Pilot 0 component/recovery suites
npm run lint && npm run format:check && npm run typecheck
npx playwright test --config playwright.components.config.ts \
  admin-identity.spec.ts central-identity.spec.ts managed-security.spec.ts \
  hosted-session.spec.ts hosted-recovery.spec.ts hosted-settings.spec.ts admin-lite.spec.ts
npm run test:recovery
# Optional hosted/smoke suites against a running target:
# npm run test:hosted
# npm run test:smoke

# Core hosted Python proofs & contracts
PYTHONPATH=apps/server .venv/bin/pytest \
  apps/server/app/platform/tests/test_hosted_artifacts.py \
  apps/server/app/platform/tests/test_hosted_proofs.py \
  apps/server/app/platform/tests/test_hosted_ui_contracts.py \
  apps/server/app/platform/tests/test_schema_resources.py \
  apps/server/app/platform/tests/test_hosted_schema.py \
  scripts/tests/test_hosted_packaging.py \
  scripts/tests/test_h06_image_schema_qualification.py \
  scripts/tests/test_h06_observability_and_budgets.py \
  scripts/tests/test_h06_pilot0_operations_economics.py -q
```

---

## 2. Mac Docker Desktop Development Lab

```bash
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
export EPM_LAB="$HOME/Desktop/Property-Management-Data/hosted-mvp-qualification/dev"

# Verify pinned AMD64 candidate images outside checkout (no tags)
.venv/bin/python deploy/hosted-mvp/lab/desktop.py \
  --admin "$(cat "$EPM_LAB/admin-image-id")" \
  --operator "$(cat "$EPM_LAB/operator-image-id")" \
  --output "$EPM_LAB/desktop-check.json"

# Inspect loopback unavailable pages (Admin :18801, Operator :18802)
docker compose -p epm-h02-dev -f deploy/hosted-mvp/lab/compose.yaml up -d
docker compose -p epm-h02-dev -f deploy/hosted-mvp/lab/compose.yaml down
```

### Interactive Local Hosting Test Containers (Admin + Operator Only)

Runs interactive local Docker containers for **Admin** and **Operator** with their real compiled React UIs, real FastAPI routers, and schema-validated SQLite stores (`admin.sqlite`, `hosted-access.sqlite`, `property-management.sqlite`), while intentionally skipping Caddy, Cloudflare Tunnel, Firebase, `epm-backup-proxy`, `epm-egress-proxy`, `epm-host-guardian`, and Ops Agent.

> **Test-only environment:** Production builds and host deployments continue to use `Dockerfile.admin`, `Dockerfile.operator`, `shared_identity_entry.py`, and `operator_entry.py`.

1. **Build compiled frontend bundles** (required whenever frontend code changes) from `application/`:
   ```bash
   npm run build && npm run build:admin && npm run build:central
   ```
2. **Start, inspect, or reset containers** from `application/`:
   ```bash
   # Build and start Admin + Operator containers
   docker compose -f deploy/hosted-mvp/local-test/compose.yaml up -d --build
   # Or start only Operator or Admin:
   # docker compose -f deploy/hosted-mvp/local-test/compose.yaml up -d --build operator

   # Check container health
   docker compose -f deploy/hosted-mvp/local-test/compose.yaml ps

   # Stop containers (keeps seeded SQLite volumes)
   docker compose -f deploy/hosted-mvp/local-test/compose.yaml down

   # Wipe synthetic SQLite volumes to re-seed cleanly after schema changes
   docker compose -f deploy/hosted-mvp/local-test/compose.yaml down -v
   ```
3. **Local URLs:**
   - **Admin** (`epm-local-admin`): `http://localhost:18801` — Real Admin-lite UI & APIs backed by `admin.sqlite` (Free v1 policy, capacity snapshot, seeded `demo` operator)
   - **Operator** (`epm-local-operator`): `http://localhost:18802` — Real Operator UI & APIs backed by `hosted-access.sqlite` + synthetic `demo/seed.py` business workspace
4. **Local auth & health helper routes:**
   - By default (`EPM_LOCAL_AUTO_LOGIN=1`), visiting `/` automatically mints a real SQLite-backed session cookie and loads the authenticated UI. Set `EPM_LOCAL_AUTO_LOGIN=0` to start unauthenticated and sign in manually via `/__local__/sign-in`.
   - `GET /__local__/sign-in` — Mint a fresh real session cookie and redirect to `/`.
   - `GET /__local__/sign-out` — Revoke the current session cookie and redirect to `/?signed_out=1`.
   - `GET /__local__/status` — Inspect container status, IDs, and session state.
   - `GET /health/live` and `GET /health/ready` — Liveness and readiness probes.

---

## 3. Native Linux Qualification (Lima Clones)

Preserve stopped baseline VMs (`epm-quota-test`, `epm-h02-runtime`, `epm-h02-8`); clone into a fresh VM name with `--mount-none` (verify `findmnt -rn -t virtiofs,9p,fuse.sshfs` prints nothing). Package immutable source snapshots with `deploy/hosted-mvp/lab/snapshot.py`.

Establish kernel prerequisites explicitly after every boot:

```bash
sudo modprobe quota_v2
sudo modprobe br_netfilter
sudo sysctl -w net.bridge.bridge-nf-call-iptables=1 net.bridge.bridge-nf-call-ip6tables=1
```

| Suite | Driver & Opt-In |
| --- | --- |
| **Runtime sandbox & quotas** | `EPM_RUN_PROJECT_QUOTA_QUALIFICATION=1` · `sandbox/qualify_runtime.py --run` |
| **Connected bridge/firewall + sandbox** | `EPM_RUN_PROJECT_QUOTA_QUALIFICATION=1` · `gateway/qualify_connected.py --run` |
| **Two-phase guest reboot** | `EPM_RUN_PROJECT_QUOTA_QUALIFICATION=1` · `lab/qualify_reboot.py before` → `sudo systemctl reboot` → `lab/qualify_reboot.py after --root <lab>` |
| **Gateway / containment / network / services / tunnel / egress** | `EPM_RUN_GATEWAY_QUALIFICATION=1` · `gateway/qualify_{gateway,containment,network,services,tunnel,egress}.py` |
| **Shared identity & identity reboot/drift** | `gateway/qualify_shared_identity.py <image_sha256> /usr/bin/caddy` and `gateway/qualify_identity_reboot.py {before,after}` |

---

## 4. Native GCP Qualification Drivers (`epm-h02-host`)

Always upload clean macOS-safe tarballs (`COPYFILE_DISABLE=1 tar --no-xattrs --exclude='._*'`), run with `/opt/epm/python/bin/python3` (3.14) or `/opt/epm/host-agent/bin/python`, remove `/tmp` staging directories, and stop `epm-h02-host` when idle during qualification.

| Qualification Gate | Driver & Validation |
| --- | --- |
| **Host principals, retained disk & reboot** | `gcp/qualify_principals.py`, `gcp/qualify_host.py {before,after}`, `lab/qualify_reboot.py {before,after}` |
| **Host capacity profile** | `EPM_RUN_CAPACITY_QUALIFICATION=1` · `gcp/measure_capacity.py` |
| **Free + recovery reserve sizing (`ext4 prjquota`)** | `EPM_RUN_H05_SIZING_QUALIFICATION=1` · `gcp/qualify_h05_sizing.py --gcp <out> <operator_image> <tar_sha256> <h04_sizing.json>` |
| **9-case `image_schema.json` (6 stores)** | `gcp/qualify_h06_image_schema.py <output.json>` (paired with zero-checkout `docker run` verification of `epm-pilot0-admin` & `epm-pilot0-operator`) |
| **Live R2 + Cloud KMS + `SO_PEERCRED` proxy** | `gcp/qualify_h06_live_r2_kms.py --credentials-file <r2.json> --admin-key-ref ... --operator-key-ref ... --output <out.json>` (verifies cross-key denial, path-traversal denial, tamper rejection, and 0 remaining disposable R2 objects) |
| **17-case `recovery.json` + joint H04/H05 handoff** | `gcp/qualify_h05_recovery.py <output.json>` |
| **Identity proof & validator** | `identity/qualify_identity_proof.py` + `python -m app.platform.hosted_proofs validate --spec <spec.json> --report <report.json>` |
| **Observability & synthetic alerts** | `gcp/qualify_h06_observability.py <output.json>` |
| **9-case `operations_economics.json`** | `gcp/qualify_h06_pilot0.py <output.json>` |

### Release browser checks

Use the [canary rollout gate](pilot0-release-rollout.md#3-canary-and-cohort-rollout)
for every live deployment. For local qualification, exercise these workflows with
the same release images and a synthetic workspace:

1. Complete a fresh invitation/direct Google sign-in and renew with unfinished
   input. The [sign-in contract](../design/mvp/operator-sign-in.md) defines expected
   navigation, popup fallback and recovery verification.
2. Confirm **Settings → Workspace plan and storage** shows Pilot 0 limits and
   support. Free Pilot 0 has no billing or upgrade controls.
3. Sign in to Admin with Google and TOTP. Check Cohort Health, Headroom and
   Maintenance against the fixture, and test **Refresh source**.
4. Rehearse announced, in-progress and cleared maintenance. Verify unfinished
   input survives. Run [SMOKE-01 through SMOKE-05](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)
   to verify the business workflows.
