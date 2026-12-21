# STORAGE-001 Implementation Checkpoint

[R2 Evidence Storage Design](r2-evidence-storage.md) · [Hosted MVP Delivery Plan](delivery-plan.md) · [Hosted MVP Design Index](../HOSTED_MVP_DESIGN.md)

**Last updated:** 2026-12-21

## Slice Status

| Slice | Status | Summary |
| --- | --- | --- |
| **`STORAGE-001.1`** | **Implemented & locally verified** *(live GCP disposable-bucket run pending deployment of Worker + parent R2 secret)* | `epm-r2-cred-issuer.service`, Cloudflare Create-Only Evidence Worker (`onlyIf: { etagDoesNotMatch: "*" }`, zero S3 secrets), `epm-blob-proxy.service` (`SO_PEERCRED` prefix confinement, durable two-phase `blob-reservations.sqlite`, Cloud KMS wrap/unwrap, reloadable rate limits, 4-leg UTC daily-rollup `transfer-metrics.sqlite`), hardened systemd unit renderers, local-test harness, and live disposable-bucket qualification script. |
| **`STORAGE-001.2`** | Planned | Container-side `epm-evidence-cse-v1` store, `evidence_keys`, single-copy `scratch` streaming, aligned `100 MB + 256 KiB` upload budget, magic-byte/OOXML verifier, pre-I/O + in-TX idempotency, schema & `workspace_audit` updates. |
| **`STORAGE-001.3`** | Planned | Complete-R2 backup gate, reference-only backups + signed `evidence-refs.json`, 4-state restore verification, detached portable export. |
| **`STORAGE-001.4`** | Planned | Fenced `epm-evidence-gc`, verified deployment-scoped erasure, `AdmittedWorkspacePolicy` (`unmetered_fair_use`), flat `r2-sqlite-v1` `ext4 prjquota` qualification, internal ops alerts. |
| **`STORAGE-001.5`** | Planned | Operator/Admin UI updates, Pilot 0 disclosure & fair-use notice, SPA preview cache, live qualification. |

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

## Verification Evidence (2026-12-21)

- `pytest apps/server/app/modules/host_agent/tests/test_blob_storage_001_1.py apps/server/app/modules/host_agent/tests/test_host_services.py -q` → **20 passed** (includes regression coverage for all 5 findings in [STORAGE-001.1_fcb91af8_REVIEW_COMMENTS.txt](../../../pending_code_review_comments/STORAGE-001.1_fcb91af8_REVIEW_COMMENTS.txt); see [STORAGE-001.1_fcb91af8_REVIEW_RESPONSE.txt](../../../pending_code_review_comments/STORAGE-001.1_fcb91af8_REVIEW_RESPONSE.txt))
- `node --test deploy/hosted-mvp/cloudflare/evidence-worker/test/worker.test.mjs` → **4/4 passed**
- `ruff check` and `ruff format --check` on all new/modified Python files → **All checks passed / already formatted**
- `python scripts/check_module_complexity.py` → **`Module findings {}`** (zero complexity violations)
- **Workspace audit impact:** None in `STORAGE-001.1` (no operator business SQLite schema or validation rule changes; `blob-reservations.sqlite` and `transfer-metrics.sqlite` are host-side operational stores outside Operator workspaces).
- **Pending live gate:** Deploy the Cloudflare Create-Only Evidence Worker (`wrangler deploy --var WORKER_TOKEN_PUBLIC_KEY_B64:...`) and execute `qualify_storage_001_1_live.py` on the GCP host against a disposable `deployments/<uuid>/` prefix before activating `STORAGE-001.2+` on hosted workspaces.
