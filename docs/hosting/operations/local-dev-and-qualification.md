# Local Development, Lima Native Lab & GCP Qualification

Mac Docker Desktop (emulated AMD64), native ARM64 Lima, and native AMD64 GCP (`epm-h02-host`) are separate evidence scopes. Always use synthetic data only for qualification, retain raw logs outside Git, and never patch a tested snapshot in place.

---

## 1. Local Pre-Release Validation Gates

Run from `application/`:

```bash
# Frontend lint, format, typecheck & Playwright hosted component/recovery suites
npm run lint && npm run format:check && npm run typecheck
npx playwright test --config playwright.components.config.ts \
  admin-identity.spec.ts central-identity.spec.ts managed-security.spec.ts \
  hosted-session.spec.ts hosted-recovery.spec.ts hosted-settings.spec.ts \
  admin-lite.spec.ts storage-001-5.spec.ts
npm run test:recovery
# Optional smoke suite against a running target:
# npm run test:smoke

# Core hosted Python proofs, contracts, STORAGE-001 & SUB-001–003 suites
.venv/bin/python -m pytest \
  apps/server/app/platform/tests/test_hosted_artifacts.py \
  apps/server/app/platform/tests/test_hosted_proofs.py \
  apps/server/app/platform/tests/test_hosted_ui_contracts.py \
  apps/server/app/platform/tests/test_schema_resources.py \
  apps/server/app/platform/tests/test_hosted_schema.py \
  apps/server/app/modules/host_agent/tests/test_blob_storage_001_1.py \
  apps/server/app/modules/files/tests/test_storage_001_2.py \
  apps/server/app/modules/hosted_recovery/tests/test_storage_001_3.py \
  apps/server/app/modules/host_agent/tests/test_storage_001_4.py \
  apps/server/app/modules/hosted_admin/tests/test_sub_001_slice1.py \
  apps/server/app/modules/hosted_admin/tests/test_sub_001_slice2.py \
  apps/server/app/modules/hosted_admin/tests/test_sub_002_observations.py \
  apps/server/app/modules/hosted_access/tests/test_unit_capacity.py \
  scripts/tests/test_hosted_packaging.py \
  scripts/tests/test_h06_image_schema_qualification.py \
  scripts/tests/test_h06_observability_and_budgets.py \
  scripts/tests/test_h06_pilot0_operations_economics.py \
  scripts/tests/test_h07_preflight.py \
  scripts/tests/test_local_docker_fault_controls.py -q
```

---

## 2. Mac Docker Desktop Development Lab

### 2.1 Interactive Local Hosting Test Containers (Admin + Operator Only)

Self-contained local dev stack — no pre-built OCI image IDs required. Runs interactive local Docker containers for **Admin** and **Operator** with their real compiled React UIs, real FastAPI routers, and schema-validated SQLite stores (`admin.sqlite`, `hosted-access.sqlite`, `property-management.sqlite`), while intentionally skipping Caddy, Cloudflare Tunnel, Firebase, `epm-backup-proxy`, `epm-egress-proxy`, `epm-host-guardian`, and Ops Agent.

> **Test-only environment:** Production builds and host deployments continue to use `Dockerfile.admin`, `Dockerfile.operator`, `shared_identity_entry.py`, and `operator_entry.py`.

1. **Start, inspect, or reset containers** from `application/` (`local-test/Dockerfile` automatically compiles both Operator and Admin React bundles inside its `web-builder` stage whenever `--build` is passed):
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
2. **Local URLs:**
   - **Admin** (`epm-local-admin`): `http://localhost:18801` — Real Admin UI & APIs backed by `admin.sqlite` (Pilot v1 workspace policy, capacity snapshot, seeded `demo` operator)
   - **Operator** (`epm-local-operator`): `http://localhost:18802` — Real Operator UI & APIs backed by `hosted-access.sqlite` + synthetic `demo/seed.py` business workspace (for local `STORAGE-001` R2 proxy/Worker integration tests, see `local-test/local_blob_storage.py`)
3. **Local auth & health helper routes:**
   - By default (`EPM_LOCAL_AUTO_LOGIN=1`), visiting `/` automatically mints a real SQLite-backed session cookie and loads the authenticated UI. Set `EPM_LOCAL_AUTO_LOGIN=0` to start unauthenticated and sign in manually via `/__local__/sign-in`.
   - `GET /__local__/sign-in` — Mint a fresh real session cookie and redirect to `/`.
   - `GET /__local__/sign-out` — Revoke the current session cookie and redirect to `/?signed_out=1`.
   - `GET /__local__/status` — Inspect container status, IDs, and session state.
   - `GET /health/live` and `GET /health/ready` — Liveness and readiness probes.
4. **Testing Add Operator locally (Empty workspace & Sample portfolio):**
   - By default, the local stack keeps **Automatic onboarding disabled** (3 setup checks) because `/run/epm/qualification.json` is not mounted.
   - See [Testing Add Operator Locally](local-docker-test-stack.md#testing-add-operator-locally) for both **Option A** (automated disposable rehearsal via `onboarding_smoke.py`) and **Option B** (interactive browser walkthrough on `http://localhost:18801` with a short-lived local `qualification.json`).

### 2.2 Candidate OCI Image Probe (`desktop.py`) & Unavailable-Page Lab

**Prerequisite:** Run [host-provisioning-and-packaging.md §3.1](host-provisioning-and-packaging.md#31-resolve-linux-amd64-dependencies-once-pinned-base-image) once to populate `$EPM_ARTIFACTS/linux-amd64/{dependencies.lock,wheels}`.

From `application/` on macOS:

```bash
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
export EPM_ARTIFACTS="$HOME/Desktop/Property-Management-Data/hosted-mvp-qualification/build-new"
export EPM_LAB="$HOME/Desktop/Property-Management-Data/hosted-mvp-qualification/dev"
mkdir -p "$EPM_LAB"

# 1. Build frontend bundles
npm run build && npm run build:admin && npm run build:central

# 2. Package admin & operator build contexts (clean prior dirs if re-running)
rm -rf "$EPM_LAB/build-admin" "$EPM_LAB/build-operator"
.venv/bin/python scripts/hosted_package.py \
  --component admin --identity --architecture amd64 \
  --lock "$EPM_ARTIFACTS/linux-amd64/dependencies.lock" \
  --wheelhouse "$EPM_ARTIFACTS/linux-amd64/wheels" \
  --output "$EPM_LAB/build-admin"

.venv/bin/python scripts/hosted_package.py \
  --component operator --architecture amd64 \
  --lock "$EPM_ARTIFACTS/linux-amd64/dependencies.lock" \
  --wheelhouse "$EPM_ARTIFACTS/linux-amd64/wheels" \
  --output "$EPM_LAB/build-operator"

# 3. Build immutable AMD64 candidate images and write their sha256 IDs
docker buildx build --platform linux/amd64 --network=none --provenance=false \
  --load --iidfile "$EPM_LAB/admin-image-id" "$EPM_LAB/build-admin"

docker buildx build --platform linux/amd64 --network=none --provenance=false \
  --load --iidfile "$EPM_LAB/operator-image-id" "$EPM_LAB/build-operator"

# 4. Run the Mac Docker Desktop candidate probe (use a fresh --output path each run)
.venv/bin/python deploy/hosted-mvp/lab/desktop.py \
  --admin "$(cat "$EPM_LAB/admin-image-id")" \
  --operator "$(cat "$EPM_LAB/operator-image-id")" \
  --output "$EPM_LAB/desktop-check.json"

# 5. Optional: inspect loopback unavailable pages (Admin :18801, Operator :18802)
#    Shares ports 18801/18802 with §2.1; stop the local-test stack first if running:
#    docker compose -f deploy/hosted-mvp/local-test/compose.yaml down
export EPM_ADMIN_IMAGE="$(cat "$EPM_LAB/admin-image-id")"
export EPM_OPERATOR_IMAGE="$(cat "$EPM_LAB/operator-image-id")"
docker compose -p epm-h02-dev -f deploy/hosted-mvp/lab/compose.yaml up -d
docker compose -p epm-h02-dev -f deploy/hosted-mvp/lab/compose.yaml down
```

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

## 4. Native GCP qualification on an isolated candidate

Always upload clean macOS-safe tarballs (`COPYFILE_DISABLE=1 tar --no-xattrs --exclude='._*'`), run with `/opt/epm/python/bin/python3` (3.14) or `/opt/epm/host-agent/bin/python`, remove `/tmp` staging directories, and verify the candidate instance ID and data UUID before each run. Keep `epm-h02-host` running. It serves Pilot 0 and must never be used for a disposable capacity trial.

| Qualification Gate | Driver & Validation |
| --- | --- |
| **Host principals, retained disk & reboot** | `gcp/qualify_principals.py`, `gcp/qualify_host.py {before,after}`, `lab/qualify_reboot.py {before,after}` |
| **Host capacity profile** | `EPM_RUN_CAPACITY_QUALIFICATION=1` and `EPM_CAPACITY_OPERATOR_IMAGE_ID=sha256:<64 lowercase hex digits>` · `gcp/measure_capacity.py` |
| **Free + recovery reserve sizing (`ext4 prjquota`)** | `EPM_RUN_H05_SIZING_QUALIFICATION=1` · `gcp/qualify_h05_sizing.py --gcp <out> <operator_image> <tar_sha256> <h04_sizing.json>` |
| **9-case `image_schema.json` (6 stores)** | `gcp/qualify_h06_image_schema.py <output.json>` (paired with zero-checkout `docker run` verification of `epm-pilot0-admin` & `epm-pilot0-operator`) |
| **Live R2 + Cloud KMS + `SO_PEERCRED` proxy** | `gcp/qualify_h06_live_r2_kms.py --credentials-file <r2.json> --admin-key-ref ... --operator-key-ref ... --output <out.json>` (verifies cross-key denial, path-traversal denial, tamper rejection, and 0 remaining disposable R2 objects) |
| **17-case `recovery.json` + joint H04/H05 handoff** | `gcp/qualify_h05_recovery.py <output.json>` |
| **Identity proof & validator** | `identity/qualify_identity_proof.py` + `python -m app.platform.hosted_proofs validate --spec <spec.json> --report <report.json>` |
| **Observability & synthetic alerts** | `gcp/qualify_h06_observability.py <output.json>` |
| **9-case `operations_economics.json`** | `gcp/qualify_h06_pilot0.py <output.json>` |
| **`STORAGE-001` live R2/Worker, `r2-sqlite-v1` & export spool** | `gcp/qualify_storage_001_1_live.py`, `gcp/qualify_r2_sqlite_v1.py`, `gcp/qualify_export_spool.py` |

### Isolated H07 service and capacity checks

Use the [candidate inventory and measured pins](../design/mvp/h07-8-checkpoint.md#isolated-gcp-replacement). For end-to-end Add Operator testing on `epm-h07-candidate` (`epmdemo.xyz`), run `application/scripts/epm-hosted-add-operator.sh --target candidate` (and `--target pilot0` for `epm-h02-host`). For isolated host/capacity qualification, keep ingress deny-only throughout and do not provision live destinations, email, backup credentials or DNS records.

1. On a fresh candidate verify OS Login, the mounted project-quota disk, the installed host agent, the signed-off local Linux AMD64 Operator image ID and the runtime profile. Install verified Caddy and cloudflared binaries under `/opt/epm/tools`. Stage only the dedicated candidate tunnel credential as root with mode 0600 via `publish_credential`. Never pass a tunnel secret as a command argument.
2. On first installation only, use `EPM_H02_QUALIFICATION=1 /opt/epm/host-agent/bin/python -B gcp/install_services.py --isolated --domain h07.invalid --tunnel-id <candidate UUID>` from the uploaded deployment directory. This mode requires a fresh host inventory and never fetches provider secrets. If setup is interrupted, inspect retained state. Do not delete the inventory to retry.
3. Verify network policy, ingress projection, gateway, egress, tunnel and guardian with systemd. Require the sole tunnel rule to be `http_status:403`. From the tunnel principal confirm HTTP 403 on loopback port 8080 with an unregistered Host. No Operator or Admin may be serving. Stop if the mount or shared services are missing.
4. Provide a root-owned `/srv/epm/data/qualification` and a locked monotonic `qualification-projects` counter in its parent. The fresh trial starts at 2000001. Never reset an existing counter. Include the sandbox policy, `sandbox/qualification_inputs.py`, actor, runner, profile and observer in the verified qualification source manifest. Use the two capacity variables above with the host agent Python. Use the independently recorded Operator image ID, never a moving tag. Check the fixture layer prefix and retain the exact source bundle.
5. Require empty and loaded cohorts of 2, 5 and 6, six successful containment and data-preservation fault results, bounded logs and verified stops. Use `capacity_profile.validate_document` with the original progress bytes and independent `expected_source`, `expected_policy` and `expected_operator_image_id`. Preserve the report and profile hashes. A measured candidate leaves admission disabled. A stopped test container can still hold quota commitments. Review retained allocations before reuse.

#### Repeated six-Operator reliability check

For a fresh run set `EPM_CAPACITY_RELIABILITY=1` alongside both capacity variables. This keeps the two- and five-actor checks, the headroom decision before each additional actor, and the six-actor baseline. It then runs three rounds of concurrent faults with loaded recovery after each, using the same six containers. Each recovery requires successful application requests and SQLite backup output for every actor. Check for `reliability: true` in the measurement, all 12 stages in order and a validated non-admitting profile. A standard single-fault profile cannot establish this result.

If the host reserve trips, preserve `progress.json` and the runner output. Check `abort_reserve` for the resource, available bytes and threshold. Correlate the first Docker stop signal with kernel events and result timestamps in UTC. A fixture can finish writing while the daemon waits for it to exit. Post-abort files cannot qualify the interrupted stage. Verify containment and account for all retained projects before a new run. Keep the 1 GiB memory and 2 GiB per-disk abort thresholds unchanged.

#### Sustained six-Operator load

Use the same isolated candidate procedure and pinned image. Set `EPM_CAPACITY_SUSTAINED=1` and leave `EPM_CAPACITY_RELIABILITY` unset for one fault round after the sustained test. Enabling both adds three fault and recovery rounds after the sustained interval. Start with a fresh fixture allocation. Keep the protected services active and leave the pilot, credentials, DNS and mail settings alone.

The six actors each run ten consecutive loaded windows of at least 60 seconds. Each iteration reads the property endpoint and updates and backs up the benchmark SQLite database. The validator requires at least 600 seconds of common elapsed time across the actors, positive request counts, finite positive p95 latency and backup output in every window. Require the `sustained` flag, the subsequent fault and loaded recovery stages, verified stops and the expected non-admitting profile. Check the final benchmark and backup copies for integrity and the acknowledged fault row after shutdown.

Compare guest `MemAvailable` with the contemporaneous `nr_balloon_pages` count multiplied by page size, anonymous memory, cache and disk availability. Retain a separate timestamped sampler throughout ramp-up and shutdown because partial stages do not appear in the completed stage list. Never credit ballooned memory back toward the reserve. Report the lowest independent sample separately from the runner minimum. Use per-window latency summaries as such, without averaging percentiles into a global p95.

### Release browser checks

Use the [canary rollout gate](pilot0-release-rollout.md#3-canary-and-cohort-rollout)
for every live deployment. For local qualification, exercise these workflows with
the same release images and a synthetic workspace:

1. Complete a fresh invitation/direct Google sign-in and renew with unfinished
   input. The [sign-in contract](../design/mvp/operator-sign-in.md) defines expected
   navigation, popup fallback and recovery verification.
2. Confirm **Settings** shows Pilot plan / active unit count (`SUB-002`), fair-use evidence storage (no 50 MB quota bar), backup protection, and support contact, with no billing or upgrade controls.
3. Sign in to Admin with Google and TOTP. Check Cohort Health, Headroom and
   Maintenance against the fixture, and test **Refresh source**.
4. Rehearse announced, in-progress and cleared maintenance. Verify unfinished
   input survives. Run [SMOKE-01 through SMOKE-05](../../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)
   to verify the business workflows.
