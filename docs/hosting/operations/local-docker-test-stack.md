# Local Docker Hosted Test Environment

Runs the real Operator (`http://localhost:18802`) and Admin (`http://localhost:18801`) containers locally without Caddy, Cloudflare Tunnel, Firebase, backup-proxy, egress-proxy, or host-guardian. Tooling and Compose definitions live in `application/deploy/hosted-mvp/local-test/`.

## Before starting the H07 development build

Use a fresh isolated development stack. Existing Pilot 0 volumes are incompatible. Do not run the command below over an existing stack. Keep its image and volumes intact and follow the [preservation procedure](../design/mvp/automated-provisioning.md#existing-local-installations). Startup validates existing Admin stores without migration or reseeding.

In Admin, expand **Automatic onboarding disabled** to see missing prerequisites. The local directory remains usable on a compatible store. Adding operators requires the remaining runtime and qualification checks.

## Quick Start

```bash
cd application/deploy/hosted-mvp/local-test
docker compose up --build -d
```

## Provisioning profile

Use a **fresh, isolated development stack** with a trusted Docker daemon accessible to group 0. The controller alone receives the Docker socket. Admin and the worker have no Docker authority. Build and pin the image before the first start.

```bash
docker compose build admin
export EPM_LOCAL_IMAGE_ID="$(docker image inspect epm-local-hosting-test:dev --format '{{.Id}}')"
docker compose --profile provisioning up --no-build -d
docker compose --profile provisioning ps
```

Keep this image and pin across retries. The gateway binds to loopback on port 18803. Assigned URLs such as `http://maple.localhost:18803` deny business access until claim. Each new assignment has a separate recovery volume. The controller retains Admin and inventory snapshots on `control-recovery`. The sender-key initializer keeps its private key on `sender-private` and publishes only the public key to the worker. Preserve the keys and recovery volumes across restarts. The network-isolated `local-sender` uses `mail-recovery` for checkpoints and the independent dispatch journal, and `test-inbox` for encrypted invitations. These local copies provide no off-host protection. Exclude the inbox and test credentials from exports. See the [H07 automated provisioning design](../design/mvp/automated-provisioning.md) and [H07 qualification status](../design/mvp/h07-8-checkpoint.md).

For a qualified development fixture, open **View progress → Open test inbox → Open invitation**. A one-use handoff lasts up to one minute. The assigned host verifies it through a private socket. Reopen via Admin if it expires. Reissuing invalidates the previous generation. Choose **Continue as invited test user** or test **Use a different test account → Switch account**. Wait for Home, then check **Active** in Admin. If confirmation is delayed, **Check again** resumes the original operation. After expiry, open `/auth/start` on the assigned host for a reserved or active assignment. An unclaimed assignment still needs its current invitation. Keep the synthetic identity service isolated on loopback. No external mail is sent.

### Check the local sender

Run `docker compose --profile provisioning ps local-sender`. A healthy sender has answered a private HTTP readiness request over `/mail-channel/open.sock`. Docker restarts the service after an unexpected exit. While it is unavailable, assigned workspaces deny access. Refresh the workspace once the sender is healthy. A deliberate stop stays in effect until you start the service. If health checks keep failing, inspect `docker compose --profile provisioning logs local-sender` before retrying. Health status alone does not restart a running process.

### Preserve dynamic assignments across a stop

1. Stop dispatch with `docker compose --profile provisioning stop provision-worker provision-controller`. List candidates with `docker ps -a --filter label=project=epm-local-test --filter label=deployment=00000000-0000-4000-8000-000000009001`.
2. Use `docker inspect epm-<workspace-id>` for each candidate. Match the operator, workspace, operation, assignment digest, mounted volumes and image to the registered job and verified inventory. Stop if they disagree. Never adopt a partial assignment by name.
3. Run `docker stop epm-<workspace-id>` for each verified child, then `docker compose --profile provisioning stop`. Keep volumes and networks.
4. Resume with `docker compose --profile provisioning start admin operator provision-gateway local-sender`, then `docker start epm-<workspace-id>` for each previously verified child. Leave `provision-worker` stopped.
5. Run `docker compose --profile provisioning start provision-controller`. Wait for the gateway to answer HTTP. Run `curl --max-time 5 -sS -o /dev/null -w '%{http_code}\n' -H 'Host: unknown.localhost:18803' http://127.0.0.1:18803/api/operator/bootstrap` and expect **404**. A timeout, connection failure or status 000 does not establish denial.
6. Repeat that command with each held workspace slug in place of `unknown`. Require **403** for every held route. Check controller logs for pending route verification and resolve outstanding child failures before resuming dispatch. Verified active workspaces can serve independently while another child recovers.
7. Only after these checks, run `docker compose --profile provisioning start provision-worker`.

## Local Test Fault & State Controls (`EPM_LOCAL_TEST_CONTROLS=1`)

Enabled by default in `compose.yaml` (fail-closed `404` if `EPM_LOCAL_TEST_CONTROLS=0`). All controls live strictly in `application/deploy/hosted-mvp/local-test/` and never exist in production images.

### Inspect & Reset

```bash
# Inspect current overrides, armed faults, maintenance notice, and local backup catalog
curl -s http://localhost:18802/__local__/test/state | jq .

# Reset all overrides, faults, maintenance notice, and recovery mode
curl -s -X POST http://localhost:18802/__local__/test/reset | jq .
```

### `G-07` — Workspace Gate & Transient Bootstrap Refetch

```bash
# Non-ready gates: workspace_missing | workspace_busy | workspace_invalid | workspace_migration_required
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{"workspaceGateState":"workspace_busy"}'

# One-shot transient 503 on /api/operator/bootstrap while a form is mounted
curl -s -X POST http://localhost:18802/__local__/test/faults \
  -H 'content-type: application/json' \
  -d '{"method":"GET","path":"/api/operator/bootstrap","mode":"status","status":503,"once":true}'
```

### `G-10` — Maintenance Banners, Epoch Change & Poll Error

```bash
# Announced / in_progress / clear maintenance notice
curl -s -X POST http://localhost:18802/__local__/test/maintenance \
  -H 'content-type: application/json' \
  -d '{"state":"announced","startsAtOffsetSec":1800,"endsAtOffsetSec":3600}'

curl -s -X POST http://localhost:18802/__local__/test/maintenance \
  -H 'content-type: application/json' \
  -d '{"state":"in_progress","endsAtOffsetSec":1800}'

# Poll error stale banner on /api/operator/changes
curl -s -X POST http://localhost:18802/__local__/test/faults \
  -H 'content-type: application/json' \
  -d '{"method":"GET","path":"/api/operator/changes","mode":"status","status":503,"once":true}'

# Runtime epoch change
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{"bumpRuntimeEpoch":true}'
```

### `G-11` — Read-Only Workspace & Unavailable Preferences

```bash
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{"canWrite":false}'

curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{"preferencesUnavailable":true}'
```

### `S-05` & `S-06` — Hosted Settings, Protection, Degraded Modules & Self-Service Recovery

```bash
# Degraded / Unavailable protection (note: STORAGE-001.5 retired the 50 MB Operator quota bar;
# storageUsageOverride remains accepted by test_controls.py only for legacy/internal usage fixtures)
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{"protectionOverride":{"status":"degraded"}}'

# Tier 2 module-scoped degradation (e.g. blocked financial module or read-only module)
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{"degradedModules":[{"module":"finance","label":"Finance","accessMode":"blocked"}]}'

# Capture a real local backup point, insert an incompatible-schema point, or clear local catalog
curl -s -X POST http://localhost:18802/__local__/test/backups/capture -d '{}'
curl -s -X POST http://localhost:18802/__local__/test/backups/capture \
  -H 'content-type: application/json' -d '{"incompatibleSchema":true}'
curl -s -X POST http://localhost:18802/__local__/test/backups/capture \
  -H 'content-type: application/json' -d '{"clearCatalog":true}'

# Full-page 503 recovery_mode_active
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' -d '{"recoveryMode":true}'
```

For local `STORAGE-001` R2 blob-proxy / credential-issuer / Create-Only Worker integration tests, see `application/deploy/hosted-mvp/local-test/local_blob_storage.py` (`start_local_blob_storage_harness`).

### `S-01` — Preference Save Unknown-Outcome Retry

```bash
curl -s -X POST http://localhost:18802/__local__/test/faults \
  -H 'content-type: application/json' \
  -d '{"method":"PUT","path":"/api/operator/preferences","mode":"drop_after_commit","once":true}'
```

### Low-Volume Pagination (`H-07`, `P-01`, `O-01`, `T-01`, `L-01`, `L-04`, `MT-01`, `PR-01`)

```bash
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{
    "pageSizeOverrides": {
      "/api/operator/tenants": 5,
      "/api/operator/search?group=tenants": 5,
      "/api/operator/properties": 2,
      "/api/operator/owners": 2,
      "/api/leases/directory": 2,
      "/api/leases/*/operating-notes": 2,
      "/api/maintenance-issues": 2,
      "/api/providers": 2,
      "/api/operator/home/items?collection=needs_action": 5
    }
  }'
```

## Testing Add Operator Locally

By design, `compose.yaml` (even with `--profile provisioning`) does **not** mount `/run/epm/qualification.json`, so Admin stays in **Automatic onboarding disabled · 3 setup checks** on ordinary local stacks. Use one of the two workflows below to test **Add operator** (including **Empty workspace** and **Sample portfolio**) locally.

### Option A — Automated End-to-End Rehearsal (Recommended)

Run from `application/` with Docker Desktop, Compose supporting `!override`, Python development dependencies, npm dependencies, and Playwright Chromium installed. This leaves your ordinary local stack untouched, creates a disposable Compose project on free ephemeral loopback ports, mounts a short-lived local `qualification.json` for two synthetic inboxes (`oak@example.invalid` Empty workspace and `ash@example.invalid` Sample portfolio), verifies test-inbox claim, login, cross-workspace cookie isolation, draft continuity, and stack restarts, and removes all disposable resources on exit.

```bash
cd application
docker build -f deploy/hosted-mvp/local-test/Dockerfile -t epm-h078:check .
EPM_LOCAL_IMAGE_ID=epm-h078:check PYTHONPATH=apps/server:deploy/hosted-mvp/local-test \
  .venv/bin/python -m pytest -q apps/server/app/modules/host_agent/tests/onboarding_smoke.py
```

Child cleanup compares the deployment, project, operator, workspace, and operation labels with the temporary registry. If interrupted, retain the registry, compare those labels before retiring any child, and stop on discrepancies. Never prune Docker globally. The `epm-h078:check` image remains available for repeat runs.

### Option B — Interactive Browser Test (`http://localhost:18801`)

Use this when you want to click through **Add operator**, **Setup progress**, **Open test inbox**, and the newly provisioned workspace (`http://<slug>.localhost:18803`) manually in your browser.

> **Do not rebuild after initializing volumes:** `admin_server.py` pins `EPM_LOCAL_IMAGE_ID` into `admin.sqlite` on first boot and exits with `ValueError: Local fixture or image changed` if the image digest changes against existing volumes. Always reset volumes (`down -v`) before rebuilding, or keep the original image ID.

#### 1. Reset any old local-test stack and build once

```bash
cd application/deploy/hosted-mvp/local-test
docker compose --profile provisioning down -v
docker compose build admin
export EPM_LOCAL_IMAGE_ID="$(docker image inspect epm-local-hosting-test:dev --format '{{.Id}}')"
```

#### 2. Generate a short-lived local `qualification.json` and Compose override

`Qualification` is the same contract in Hosted and Local Docker (`available()` enforces `now < valid_until` in `automation.py`). Keeping the local file short-lived and unmounted by default ensures qualification evidence fails closed when stale and prevents a synthetic local fixture from staying permanently active or being mistaken for hosted evidence. For longer local sessions, you can increase the `valid_until` offset (default below is 2 hours).

Run from `application/deploy/hosted-mvp/local-test` (allows `oak@example.invalid` and `ash@example.invalid`, and pins `demo/dataset.json` so **Sample portfolio** is selectable):

```bash
../../../.venv/bin/python - <<'PY'
from hashlib import sha256
import os
from pathlib import Path
from time import time
import sys

sys.path.insert(0, "../../../apps/server")
sys.path.insert(0, ".")
from common import DEPLOYMENT_ID, RELEASE_ID
from app.modules.hosted_admin.infrastructure.automation import (
    Deployment, InstalledRelease, Profile, Qualification,
)

pin = os.environ["EPM_LOCAL_IMAGE_ID"]
seed = Path("../../../demo/dataset.json").read_bytes()
q = Qualification(
    deployment=Deployment(profile=Profile.LOCAL, deployment_id=DEPLOYMENT_ID),
    host_id=DEPLOYMENT_ID,
    revision=1,
    valid_until=int(time() * 1000) + 7_200_000,
    route_slots=3,
    worker_verified=True,
    recovery_verified=True,
    delivery_verified=True,
    routes_verified=True,
    rollout_verified=True,
    eligible_emails=("oak@example.invalid", "ash@example.invalid"),
    releases=(
        InstalledRelease(
            release_id=RELEASE_ID,
            digest=pin.removeprefix("sha256:"),
            seed_digest=sha256(seed).hexdigest(),
            seed_bytes=len(seed),
        ),
    ),
)
Path("/tmp/epm-local-qualification.json").write_text(q.model_dump_json(indent=2))
Path("/tmp/epm-local-qual-override.yaml").write_text(
    "services:\n"
    "  admin:\n"
    "    volumes:\n"
    "      - /tmp/epm-local-qualification.json:/run/epm/qualification.json:ro\n"
)
print("Wrote /tmp/epm-local-qualification.json and /tmp/epm-local-qual-override.yaml")
PY
```

#### 3. Start the provisioning stack (without rebuilding)

```bash
docker compose --profile provisioning \
  -f compose.yaml \
  -f /tmp/epm-local-qual-override.yaml \
  up --no-build -d

docker compose --profile provisioning ps
```

Confirm `epm-local-admin`, `epm-local-operator`, and `epm-local-hosting-test-local-sender-1` are `healthy` and `epm-local-provision-gateway`, `provision-controller`, and `provision-worker` are `Up`.

#### 4. Walk through Add Operator in the browser

1. Open `http://localhost:18801` (auto-signed-in local Admin).
2. Click **Add operator** and enter:
   - **Display name:** `Oak` (or `Ash`)
   - **Invited email:** `oak@example.invalid` (or `ash@example.invalid`)
   - **Workspace slug:** `oak` (or `ash`)
   - **Support contact:** `help@example.invalid`
   - **Initial workspace data:** **Empty workspace** or **Sample portfolio**
3. Click **Review assignment**, check **Confirm this local test assignment**, and click **Create and invite**.
4. Wait on **Setup progress** until all steps complete and **Open test inbox** appears.
5. Click **Open test inbox → Open invitation**.
6. In the new tab, click **Continue as invited test user** to land on `http://oak.localhost:18803/home` (or `http://ash.localhost:18803/home`), then verify Admin shows the operator as **Active**.

#### 5. Tear down when finished

Dynamic child containers (`epm-<workspace-id>`) are created outside Compose, so remove verified local-test children before `down -v`:

```bash
docker ps -aq --filter label=project=epm-local-test | xargs -r docker rm -f
docker compose --profile provisioning down -v
docker network ls -q --filter label=project=epm-local-test | xargs -r docker network rm
docker volume ls -q --filter label=project=epm-local-test | xargs -r docker volume rm
rm -f /tmp/epm-local-qualification.json /tmp/epm-local-qual-override.yaml
```
