# STORAGE-001 Implementation Checkpoint

[R2 Evidence Storage Design](r2-evidence-storage.md) · [Hosted MVP Delivery Plan](delivery-plan.md) · [Hosted MVP Design Index](../HOSTED_MVP_DESIGN.md)

**Last updated:** 2026-12-21

## Slice Status

| Slice | Status | Summary |
| --- | --- | --- |
| **`STORAGE-001.1`** | **Implemented & locally verified** *(live GCP disposable-bucket run pending deployment of Worker + parent R2 secret)* | `epm-r2-cred-issuer.service`, Cloudflare Create-Only Evidence Worker (`onlyIf: { etagDoesNotMatch: "*" }`, zero S3 secrets), `epm-blob-proxy.service` (`SO_PEERCRED` prefix confinement, durable two-phase `blob-reservations.sqlite`, Cloud KMS wrap/unwrap, reloadable rate limits, 4-leg UTC daily-rollup `transfer-metrics.sqlite`), hardened systemd unit renderers, local-test harness, and live disposable-bucket qualification script. |
| **`STORAGE-001.2`** | **Implemented & locally verified** | Container-side `epm-evidence-cse-v1` chunked `AES-256-GCM` crypto, durable `evidence_keys` in `recovery.sqlite` + 30-min KEK cache, `R2ProxyContentStore` (two-phase in-TX lease fence, verified dedup, `412` full-decrypt recovery, `O(1)` `Range`), magic-byte/OOXML upload verifier + category caps, `512 MiB` `UploadScratchPool` + single-copy staging, aligned `100 MB + 256 KiB` hosted upload budget + 30s idle / 300s total timeout, `file_content_locations` `'r2'` schema, `workspace_audit` R2 reporting, and `docs/database/` updates. |
| **`STORAGE-001.3`** | **Implemented & locally verified** | Complete-R2 backup preflight gate, `epm-hosted-recovery-v2-r2-refs` reference-only backups (embedding wrapped `evidence_keys` + sorted `blob_refs`), authoritative `evidence_ref_publication_state` + Ed25519-signed `evidence-refs.json`, incremental restore headroom preflight, 4-state R2 restore verification (`missing` / `verification_pending` / `quarantined` / transient outage), and streamed detached portable export rewriting `'r2'` → `'local'` in `O(1)` scratch inodes. |
| **`STORAGE-001.4`** | **Implemented & locally verified** | Fenced `epm-evidence-gc` (7-day grace, durable two-phase `committing` fence, authoritative `evidence_ref_publication_state` + signed `evidence-refs.json` + live/`prior-N` checks), verified deployment-scoped true erasure (`epm-evidence` + `epm-backups`), `AdmittedWorkspacePolicy` (`quota_mode = "unmetered_fair_use"`, `usable_bytes = NULL`) across `admin.sqlite`/`access.sqlite`/admission/usage, flat `r2-sqlite-v1` `ext4 prjquota` profile (`1 GiB / 64 MiB / 1.25 GiB`), and internal ops + combined GCP/Cloudflare gross budget alerts. |
| **`STORAGE-001.5`** | **Implemented & locally verified** *(live GCP/Cloudflare Worker rollout qualification pending)* | Operator Settings quota-bar removal + fair-use & Pilot 0 disclosure + restored evidence integrity status, category upload validation & `429`/`503` error formatting, degraded/missing/quarantined download & badge UX, bounded tab-scoped in-memory SPA preview cache (25 items / 50 MiB, cleared on pause/logout/workspace switch/unload), Range-backed audio/video playback, Admin internal SQLite/R2 & `/api/admin/storage-budget` diagnostics, and Playwright component tests. |

## `STORAGE-001.1` Deliverables

- **Contracts, validators & Ed25519 Worker tokens:** `application/apps/server/app/modules/host_agent/infrastructure/blob_contracts.py`
- **Durable two-phase reservation & GC fence store (`blob-reservations.sqlite`):** `application/apps/server/app/modules/host_agent/infrastructure/blob_reservations.py`
- **4-leg UTC daily-rollup transfer metrics, fair-use alert evaluator & reloadable rate limiter (`transfer-metrics.sqlite`):** `application/apps/server/app/modules/host_agent/infrastructure/blob_metrics.py`
- **Isolated R2 temporary credential & Ed25519 token issuer (`epm-r2-cred-issuer.service`):** `application/apps/server/app/modules/host_agent/infrastructure/r2_cred_issuer.py`
- **Create-Only Worker HTTP client, R2 read-only client & local read transport:** `application/apps/server/app/modules/host_agent/infrastructure/blob_transport.py`
- **Host streaming blob & KMS proxy (`epm-blob-proxy.service`):** `application/apps/server/app/modules/host_agent/infrastructure/blob_proxy.py`
- **Hardened systemd unit templates (`r2_cred_issuer`, `blob_proxy`):** `application/apps/server/app/modules/host_agent/infrastructure/host_services.py` and `service_config.py`
- **Cloudflare Create-Only Evidence Worker (native R2 binding, zero S3 secrets):** `application/deploy/hosted-mvp/cloudflare/evidence-worker/` (`wrangler.toml`, `src/index.mjs`, `test/worker.test.mjs`, `README.md`)
- **Local-test harness:** `application/deploy/hosted-mvp/local-test/local_blob_storage.py`
- **Live disposable-bucket permission qualification script:** `application/deploy/hosted-mvp/gcp/qualify_storage_001_1_live.py`
- **Focused unit & integration tests:** `application/apps/server/app/modules/host_agent/tests/test_blob_storage_001_1.py`

## `STORAGE-001.2` Deliverables

- **Chunked CSE crypto (`epm-evidence-cse-v1`):** `application/apps/server/app/modules/files/infrastructure/cse_crypto.py`
- **Durable `evidence_keys` store + 30-min KEK cache:** `application/apps/server/app/modules/files/infrastructure/evidence_keys.py` and `application/database/recovery-migrations/versions/recovery_0001_initial.py`
- **Hosted R2 `FileContentStore`:** `application/apps/server/app/modules/files/infrastructure/r2_content_store.py`
- **Upload verifier (allowlist, magic bytes, OOXML zip-bomb defense, category limits):** `application/apps/server/app/modules/files/application/upload_verifier.py`
- **Single-copy `scratch` streaming & `512 MiB` upload reservation pool:** `application/apps/server/app/modules/files/infrastructure/upload_scratch.py`
- **Aligned `100 MB + 256 KiB` upload budgets & `no-store` serving:** `application/apps/server/app/modules/hosted_access/api/request_body.py`, `managed_business.py`, `configuration.py`, `files/api/router.py`, `files/application/service.py`, `inspections/api/router.py`, `inspections/application/service.py`
- **Schema, `workspace_audit` & DB dictionaries:** `application/database/sqlite-migrations/versions/0001_initial_schema.py`, `files/infrastructure/sqlalchemy_models.py`, `sqlite_repository.py`, `schema_validation.py`, `app/workspace_audit.py`, `docs/database/operator-business/files-intake-ai-and-platform.md`, `docs/database/operator-recovery.md`, `docs/database/overview.md`, `docs/database/schema-resources.md`
- **Focused tests:** `application/apps/server/app/modules/files/tests/test_storage_001_2.py`

## `STORAGE-001.3` Deliverables

- **Recovery schema & manifest contracts:** `application/database/recovery-migrations/versions/recovery_0001_initial.py` (`evidence_ref_publication_state`), `application/apps/server/app/modules/hosted_recovery/domain/models.py` (`epm-hosted-recovery-v2-r2-refs`, `EvidenceKeySnapshot`, `BlobRefEntry`), `application/apps/server/app/modules/hosted_recovery/infrastructure/engine.py`
- **Complete-R2 gate, signed inventory, headroom preflight & 4-state restore reconciliation:** `application/apps/server/app/modules/workspace/infrastructure/r2_recovery.py` and `hosted_recovery.py`
- **Streamed detached portable operator export (`O(1)` scratch inodes, offline-restorable `EPMB`):** `application/apps/server/app/modules/workspace/infrastructure/portable_export.py`
- **Database docs:** `docs/database/operator-recovery.md`, `docs/database/overview.md`
- **Focused tests:** `application/apps/server/app/modules/hosted_recovery/tests/test_storage_001_3.py`

## `STORAGE-001.4` Deliverables

- **Fenced `epm-evidence-gc` orphan sweep:** `application/apps/server/app/modules/host_agent/infrastructure/evidence_gc.py` and `host_services.py` (`evidence_gc` unit)
- **Verified deployment-scoped true erasure runner:** `application/apps/server/app/modules/host_agent/infrastructure/evidence_erasure.py`
- **`AdmittedWorkspacePolicy` (`unmetered_fair_use`, `usable_bytes = NULL`) & schema constraints:** `application/database/admin-migrations/versions/admin_0001_initial.py`, `application/database/hosted-access-migrations/versions/access_0001_initial.py`, `hosted_access/application/source_contracts.py`, `handoff_channel.py`, `hosted_access/infrastructure/schema_store.py`, `source_lifecycle.py`, `usage_accounting.py`, `claim_grant.py`, `hosted_admin/infrastructure/policy_bootstrap.py`, `admin_control.py`, `provision_worker.py`, `host_agent/infrastructure/manual_provision.py`, `assignment_workspace.py`, `platform/hosted_contracts/ui_states.py`
- **Flat `r2-sqlite-v1` `ext4 prjquota` profile & internal ops / combined gross budget alerts:** `application/apps/server/app/modules/hosted_admin/infrastructure/capacity_store.py` and `storage_alerts.py`
- **Database docs:** `docs/database/admin-registry.md`, `docs/database/operator-access.md`, `docs/database/admin-operations.md`
- **Focused tests:** `application/apps/server/app/modules/host_agent/tests/test_storage_001_4.py`

## `STORAGE-001.5` Deliverables

- **Bounded tab-scoped in-memory preview cache & upload validation:** `application/apps/web/src/shared/preview-cache.ts` and `application/apps/web/src/shared/upload-validation.ts`
- **Operator Settings (quota-bar retirement, fair-use & Pilot 0 disclosure, restored evidence integrity summary):** `application/apps/web/src/app/hosted-settings.tsx`
- **Degraded/missing/quarantined UX, preview cache integration, media playback & upload feedback:** `application/apps/web/src/shared/file-download.tsx`, `application/apps/web/src/workflows/evidence-item.tsx`, `application/apps/web/src/workflows/inspection-evidence.tsx`, `application/apps/web/src/workflows/concern-evidence.tsx`
- **Admin internal SQLite/R2 diagnostics & `/api/admin/storage-budget` badge card:** `application/apps/web/src/admin/admin-api.ts` and `application/apps/web/src/admin/AdminWorkspace.tsx`
- **ESLint Cloudflare Worker/test globals & Playwright component tests:** `application/eslint.config.mjs`, `application/apps/web/component-tests/hosted-settings.spec.ts`, `application/apps/web/component-tests/admin-lite.spec.ts`, `application/apps/web/component-tests/storage-001-5.spec.ts` (`storage-001-5.html`, `storage-001-5-fixture.tsx`)

## Verification Evidence (2026-12-21)

- `npm run lint && npm run format:check && npm run typecheck && npm run build:admin` → **passed** (`0` warnings/errors, 275 TypeScript source files, Admin production bundle built cleanly)
- `npx playwright test --config playwright.components.config.ts hosted-settings.spec.ts admin-lite.spec.ts storage-001-5.spec.ts` → **13 passed** (`STORAGE-001.5` quota-bar removal, fair-use & Pilot 0 disclosure in Light/Dark at 390/900/1440px, `verification_pending`/`missing`/`quarantined` states, `503` retry & `409` quarantine download UX, category upload limits & `429 Retry-After`, bounded preview cache reuse & session-pause eviction, Admin `/api/admin/storage-budget` & internal SQLite/R2 diagnostics; no DB schema changes so `workspace_audit` required no changes)

- `pytest apps/server/app/modules/host_agent/tests/test_storage_001_4.py apps/server/app/modules/host_agent/tests/test_host_services.py apps/server/app/modules/hosted_admin/tests/test_h04_schema_bootstrap.py apps/server/app/modules/hosted_access/tests/test_identity_persistence.py apps/server/app/modules/hosted_access/tests/test_h04_source_usage_settings.py apps/server/app/platform/tests/test_hosted_schema.py apps/server/app/platform/tests/test_access_schema.py apps/server/app/platform/tests/test_hosted_ui_contracts.py -q` → **308 passed** (`STORAGE-001.4` fenced GC, verified erasure, `AdmittedWorkspacePolicy` schema/admission/>50 MB, `r2-sqlite-v1` capacity profile & near-cap 320 MiB restore headroom, ops/budget alerts, and `epm-evidence-gc` unit hardening; no Operator business SQLite schema changes so `workspace_audit` required no changes)

- `pytest apps/server/app/modules/hosted_recovery/tests/test_storage_001_3.py apps/server/app/modules/hosted_recovery/tests/test_h05_operator_restore_and_recovery_mode.py apps/server/app/modules/files/tests/test_storage_001_2.py -q` → **28 passed** (includes re-review regression coverage for Findings #3, #5, #6, #7 at `012a7385` in [STORAGE-001.3_b33efb09_REVIEW_COMMENTS.txt](../../../pending_code_review_comments/STORAGE-001.3_b33efb09_REVIEW_COMMENTS.txt); see [STORAGE-001.3_b33efb09_REVIEW_RESPONSE.txt](../../../pending_code_review_comments/STORAGE-001.3_b33efb09_REVIEW_RESPONSE.txt))

- `pytest apps/server/app/modules/files/tests/test_storage_001_2.py apps/server/app/modules/hosted_access/tests/test_h04_hosted_business_composition.py -q` → **20 passed** (includes real `IdentityBinding` / `WorkspaceScope` / `OperatorDeployment` launcher startup verification via `operator_entry.candidate()` with proxy substitute for Finding #6 in [STORAGE-001.2_0c830654_REVIEW_COMMENTS.txt](../../../pending_code_review_comments/STORAGE-001.2_0c830654_REVIEW_COMMENTS.txt); see [STORAGE-001.2_0c830654_REVIEW_RESPONSE.txt](../../../pending_code_review_comments/STORAGE-001.2_0c830654_REVIEW_RESPONSE.txt))
- `pytest apps/server/app/modules/files/tests/test_storage_001_2.py apps/server/app/modules/inspections/tests/test_command_readiness.py apps/server/app/modules/files/tests/test_verification_and_replay.py -q` → **27 passed**
- `pytest apps/server/app/modules/host_agent/tests/test_blob_storage_001_1.py apps/server/app/modules/host_agent/tests/test_host_services.py -q` → **20 passed** (includes regression coverage for all 5 findings in [STORAGE-001.1_fcb91af8_REVIEW_COMMENTS.txt](../../../pending_code_review_comments/STORAGE-001.1_fcb91af8_REVIEW_COMMENTS.txt); see [STORAGE-001.1_fcb91af8_REVIEW_RESPONSE.txt](../../../pending_code_review_comments/STORAGE-001.1_fcb91af8_REVIEW_RESPONSE.txt))
- `node --test deploy/hosted-mvp/cloudflare/evidence-worker/test/worker.test.mjs` → **4/4 passed**
- `ruff check` and `ruff format --check` on all new/modified Python files → **All checks passed / already formatted**
- `python scripts/check_module_complexity.py` → **`Module findings {}`** (zero complexity violations)
- **Workspace audit impact:** None in `STORAGE-001.1` (no operator business SQLite schema or validation rule changes; `blob-reservations.sqlite` and `transfer-metrics.sqlite` are host-side operational stores outside Operator workspaces).
- **Pending live gate:** Deploy the Cloudflare Create-Only Evidence Worker (`wrangler deploy --var WORKER_TOKEN_PUBLIC_KEY_B64:...`) and execute `qualify_storage_001_1_live.py` on the GCP host against a disposable `deployments/<uuid>/` prefix before activating `STORAGE-001.2+` on hosted workspaces.
