# Local Docker Hosted Test Environment

Runs the real Operator (`http://localhost:18802`) and Admin (`http://localhost:18801`) containers locally without Caddy, Cloudflare Tunnel, Firebase, backup-proxy, egress-proxy, or host-guardian.

## Quick Start

```bash
cd application/deploy/hosted-mvp/local-test
docker compose up --build -d
```

## Local Test Fault & State Controls (`EPM_LOCAL_TEST_CONTROLS=1`)

Enabled by default in `compose.yaml` (fail-closed `404` if `EPM_LOCAL_TEST_CONTROLS=0`). All controls live strictly in `local-test/` and never exist in production images.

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

### `S-05` & `S-06` — Hosted Storage, Protection & Self-Service Recovery

```bash
# >= 90% storage warning and Degraded / Unavailable protection
curl -s -X POST http://localhost:18802/__local__/test/state \
  -H 'content-type: application/json' \
  -d '{"storageUsageOverride":{"usedPercent":93},"protectionOverride":{"status":"degraded"}}'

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
