# Pilot 0 cohort rollout and cleanup

**Date** December 2, 2026 (Pacific)  
**Release** `pilot0-20261202-5f9fa5d9-release-findings`  
**Image** `sha256:0964bd80e773e5c21ddf58f977069825baadb5583026d194e4c88d96c025830d`

[Preflight findings](live-interaction-test-results-2026-12-02-cohort-preflight.md) · [Remediation checkpoint](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md#cohort-promotion-preflight)

## Migration qualification

The exact Demo A image first rejected copies of both target business databases at the `operator_recovery_records` form-key constraint. The [offline migration](../../application/scripts/pilot0_recovery_form_upgrade.py) adds `lease.correct_start_date` to that constraint. The tool rebuilds only the affected table on a separate copy, preserves row IDs, and checks every table's logical rows, unrelated schema, SQLite integrity, and foreign keys before running the exact image's business validator.

| Scope | Isolated validation | New verified point before first start | Readiness after activation |
| --- | --- | --- | --- |
| Demo C | 19 logical rows preserved. Repeat was already current, and an unsupported source was rejected. | `3fa5d37e-fbc1-4642-bb61-8a93a6d81b28` | HTTP 200 |
| WWJDF | 19 logical rows preserved. Repeat was already current, and an unsupported source was rejected. | `9d110163-6038-4225-be63-57681ea88e8d` | HTTP 200 |

Each original workspace matched a fresh verified off-host recovery point after Docker stopped. Each migrated copy was separately verified off-host before startup, since the schema change alters the backup fingerprint even with identical business rows. The source file and serving image were held through readiness behind a maintenance fence. The automatic production rollback path was not triggered. Ruff lint and format checks passed for the migration tool.

## Live smoke checks

The designated Demo A canary passed all five checks after each activation. Both upgraded workspaces reopened after their gates.

| ID | Workflow | After Demo C activation | After WWJDF activation |
| --- | --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Pass | Pass |
| SMOKE-02 | Home, search and overview read parity | Pass | Pass |
| SMOKE-03 | Tenant draft recovery, lease draft lifecycle and cleanup | Pass | Pass |
| SMOKE-04 | Expense lifecycle, reporting parity and logical storage | Pass | Pass |
| SMOKE-05 | Maintenance, appointment scheduling, Home calendar and cleanup | Pass | Pass |

## Admin release catalog

Release `0104f2bf-0ac1-5f61-b394-9ecbff5f01ed` is the only qualified Operator choice. Three older entries were withdrawn and preserved as history. Desired and observed assignments for Demo A, Demo C, and WWJDF match the new ID. The host launcher resolved each assignment to the exact active image. Admin database integrity and foreign-key checks passed.

## Cleanup

Host cleanup removed 17 stopped containers, 27 unused release image tags, 11 local data and catalog backup copies, 11 obsolete launcher and Admin script copies, 30 staging paths and unused Docker build cache. Root free space rose from 2,821,005,312 to about 11,780,000,000 bytes. Filesystem usage fell from 86% to 41%. The active Operator and Admin images were retained.

Off-host cleanup removed 20 older points and 389 unreferenced encrypted chunks. The newest point in each scope passed encrypted readback before and after pruning. Each catalog retains one verified point and records retired points as pruned.

| Scope | Retired points removed | Current verified point |
| --- | --- | --- |
| Demo A | 6 | `b35d548e-c7ba-4d1a-a58e-8075be580221` |
| Demo C | 5 | `3fa5d37e-fbc1-4642-bb61-8a93a6d81b28` |
| WWJDF | 4 | `9d110163-6038-4225-be63-57681ea88e8d` |
| Admin control | 5 | `597ab42e-2611-4646-b914-1a9acd9c58ce` |

The final host check confirmed all three Operator containers healthy on the new pin, the active Admin image still running, and one selectable Operator release. Demo A had zero unfinished forms and retained 14 active properties, 12 tenants, and 20 providers. The temporary browser session was removed.
