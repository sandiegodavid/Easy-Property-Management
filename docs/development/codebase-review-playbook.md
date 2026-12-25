# Full Codebase Review Playbook

[Developer documentation](../README.md) · [Development tools](README.md) · [Code quality](../CODE_QUALITY.md) · [AGENTS.md](../../AGENTS.md)

Reusable methodology for running a structured, risk-ordered, end-to-end audit of the Easy Property Management (Stedana) codebase. **Do not treat this playbook as a completed review record.** For each audit run, generate a dated per-run manifest from live `git ls-files application/` counts pinned to the target commit SHA, and save wave findings as plain text under `docs/pending_code_review_comments/`.

---

## 1. Ground Rules, Scope & Severity Rubric

- **Read-only audit:** Make no code changes during review; remediate in prioritized batches after triage.
- **Actionable findings only (per [AGENTS.md](../../AGENTS.md)):** Report real defects, invariant violations, security risks, race conditions, data-loss hazards, or verifiable coverage/doc-drift gaps. Skip lint/style nits already enforced by Ruff/ESLint/Prettier and speculative refactors.
- **Exact provenance & zero-false-positive gate:** Every finding needs priority (`P0`–`P3`), module/boundary, exact `file:line` references, concrete failure mode or exploit path, and remediation direction. Independently verify every `P0`/`P1` candidate against its full call chain and existing tests before recording it.
- **Immutable IDs & plain-text deliverables:** Save wave reports to `docs/pending_code_review_comments/FULL_REVIEW_<YYYY-MM-DD>_W<N>_<AREA>_COMMENTS.txt` and a consolidated `FULL_REVIEW_<YYYY-MM-DD>_MASTER_SUMMARY.txt`. Assign immutable finding IDs (`W<N>-<NN>`) reused verbatim in `*_REVIEW_RESPONSE.txt` and follow-up re-reviews.
- **Exclusions:** Exclude only the four generated contract outputs verified byte-for-byte by `npm run contracts:check` (`packages/contracts/openapi.json`, `packages/contracts/src/generated/{schema.ts,workflows.json,workflow-dispatch.ts}`), built `dist/` bundles, lockfiles, and `docs/archive/`. **Include handwritten contract code** (`packages/contracts/src/client.ts`, `packages/contracts/src/workflows.ts`, `packages/contracts/package.json`) in manual frontend review, and inspect `dist/` bundles for artifact hygiene in Phase 0.
- **No inferred current-tree approval:** Closing findings against a historical SHA never approves later commits. Always record the exact reviewed SHA, slice file manifest (reconciled against `git ls-files application/`), exclusions, and test sample.

| Priority | Definition | Examples |
| --- | --- | --- |
| **P0** | Critical / ship-blocker: silent data corruption or loss, auth/origin/CSRF/tenant isolation bypass, secret/R2/KMS leak, broken backup/restore, irrecoverable startup crash, wrong financial ledger or double collection. | Cross-operator R2 prefix access, unauthenticated write route, float money drift, restore clobbering live DB, silent rollback failure. |
| **P1** | High: transaction/atomicity gap, idempotency/retry violation, state-machine or unit-cap bypass, unhandled crash on real operator flow, N+1/unbounded query hazard, unsafe rollout/backup script. | Missing `IMMEDIATE` transaction, changed-payload replay returning `200` instead of `409`, missing pre-restart backup guard, concurrent capacity race. |
| **P2** | Medium: edge-case domain mismatch, stale UI state/form recovery defect, API/schema/doc drift, missing negative test on a critical boundary. | Filter reset race, stale React query cache after mutation, `docs/database/` dictionary mismatch vs DDL, missing rollback/idempotency test. |
| **P3** | Low: minor UX/copy/accessibility issue, dead code or unreachable route/flag, minor runbook inconsistency. | Raw lowercase enum label, unused helper/endpoint, stale doc anchor. |

---

## 2. Phase 0 — Automated Pre-Flight Baseline

Run mechanical checks **before** manual wave reviews so reviewers start with a verified signal map and never waste effort on lint/type/contract drift. All commands run from `application/`.

| Check | Command | What It Captures |
| --- | --- | --- |
| Python lint & format | `.venv/bin/ruff check . && .venv/bin/ruff format --check .` | Baseline Ruff compliance using the installed project environment. |
| Module complexity gate | `.venv/bin/python scripts/check_module_complexity.py` | Zero-tolerance `C901`, `PLR0912`, `PLR0913`, `PLR0915` check across non-test `apps/server/app/modules/`. |
| Frontend checks | `npm run check` (`lint`, `format:check`, `typecheck`) | ESLint (`recommendedTypeChecked`, `react-hooks`, `jsx-a11y`), Prettier, and strict TypeScript across all handwritten TS/JS. |
| Generated contract parity | `npm run contracts:check` | Confirms the 4 generated OpenAPI/TS outputs match local `create_app()`. Does **not** audit handwritten `client.ts`/`workflows.ts` or hosted Admin/Operator/Central route parity. |
| Clean build & artifact hygiene | Isolated `npm ci` → `npm run build && npm run build:admin && npm run build:central` → inspect `apps/web/dist`, `apps/server/app/admin_build/dist`, `apps/server/app/central_build/dist` | Verifies reproducible builds and confirms zero `.map`, `.env*`, credentials, or workspace files leak into built bundles. |
| Static invariant sweeps | Read-only `rg` / AST pass | (1) Cross-module ORM/repository imports violating [ARCHITECTURE.md](../ARCHITECTURE.md); (2) raw SQL / f-string SQL; (3) `float()` money usage; (4) naive `datetime.now()` / `date.today()` bypassing Property timezone or explicit `asOf`; (5) hardcoded secrets/tokens; (6) `docs/database/` vs `application/database/` DDL parity. |
| Non-mutating test inventory | `.venv/bin/pytest --collect-only -q` and `npx playwright test --list` | Captures suite inventory without mutating any live target. **Never** run mutating Playwright smoke suites (`operator-smoke.spec.ts`) during Phase 0. |

Save Phase 0 results to `FULL_REVIEW_<YYYY-MM-DD>_W0_BASELINE_COMMENTS.txt`.

---

## 3. Risk-Ordered Wave Partitioning (Waves 1–7)

Partition manual review into **bounded slices of ~8–20K handwritten LOC** so every reviewer operates within a high-precision context window without skimming. Reconcile slice manifests against `git ls-files application/` so zero tracked handwritten files are missed.

| Wave | Scope | Primary Audit Focus |
| --- | --- | --- |
| **Wave 1: Security, Identity, Containment & Control Plane** | `modules/hosted_access/`, `modules/host_agent/`, `modules/hosted_admin/`, `modules/hosted_recovery/`, `hosted_candidates/`, security platform modules (`browser_transport.py`, `hosted_security_headers.py`, `hosted_logging.py`, `secrets.py`, `web_delivery.py`), `STORAGE-001` R2 credential/proxy/worker boundaries (`epm-r2-cred-issuer`, `epm-blob-proxy`, Create-Only Evidence Worker) | Loopback Host/Origin fail-closed; `X-EPM-Local-Client` isolation; `__Host-` cookies, CSRF, 30d/14d/5m revocation (`503`) & 32-session cap; `SO_PEERCRED` + Ed25519 relays; `StopRegistry`; R2 prefix fencing, Cloud KMS DEK/KEK wrapping & zero Admin offline decrypt; `r2-sqlite-v1` restore step-up & `incarnation-N`/`prior-N` swap; H07 durable provisioning/outbox & `SUB-001` policy delivery/reconciliation; Admin D5 recovery mode; per-runtime route/error matrix. |
| **Wave 2: Persistence, Schema Lifecycle, Integrity & Platform Core** | `application/database/` (all 6 stores), `platform/` (`sqlite_engine.py`, `hosted_schema.py`, `module_integrity.py`, `workspace_audit.py`, `remediation_registry.py`, `command_history/`, `locking.py`, `hosted_writer_lock.py`, `attempt_fences.py`, `api_errors.py`), `bootstrap/`, `modules/workspace/`, `modules/audit/` | Latest-format initialization, exact-schema validation & `docs/database/` parity; Tier 1 (DDL) vs Tier 2 (per-module) integrity & standalone `python -m app.workspace_audit` validator parity; `ReceiptAdapter`, `SpecAuditScope`, `validate_command_chain`; portable backup/restore (`evidence-refs.json`, secret exclusion, epoch rotation, minimal recovery mode); bootstrap adapter wiring & cross-module boundary isolation. |
| **Wave 3: Financial Core & Owner Accounting** | `modules/finance/`, `modules/owner_accounting/` | Integer USD-cent arithmetic (zero float); Property IANA timezone business dates vs UTC instants & explicit `asOf`; Lease-to-Finance explicit sync; allocation priority, NSF (`FIN-011`), late-fee (`FIN-009`) idempotency; deposit `collected` vs `held` (`FIN-013`), settlement math & zero-dollar closure; expense void/replacement lineage; atomic owner-report receipts; `SpecAuditScope` & query budgets. |
| **Wave 4: Portfolio, Leasing, Identities, Inspections & Evidence** | `modules/portfolio/`, `modules/leases/`, `modules/parties/`, `modules/tenants/`, `modules/inspections/`, `modules/files/`, `modules/intake/` | Property/Space occupancy timelines & `SUB-002`/`SUB-003` authoritative unit counting, shared cross-process capacity guard, draft preservation, and restore overage handling; atomic Lease-to-Portfolio transitions; reusable Party normalization; Inspection archive/restore/evidence lifecycle; `modules/files/` SHA-256 verification, `epm-evidence-cse-v1` client-side encryption, dedup/412-loser fail-closed checks, range playback, GC fencing, `rollback_lease`, and safe `Content-Disposition`+`nosniff`; Intake sensitive-read audit & size/count limits. |
| **Wave 5: Operations, Maintenance, Providers, Tasks, Comms, AI & Operator Composition** | `modules/maintenance/`, `modules/vendors/`, `modules/owner_management/`, `modules/tasks/`, `modules/communications/`, `modules/ai_governance/`, `modules/operator/` | Issue/quote/work/appointment lifecycles (appointments never auto-resolve issues); replacement expense links; provider category archive/restore; owner concern visibility; task reminder invariants; AI governance empty production registries, redaction/destination disclosure & pause gate; Operator recovery strictly read/prepare-only; Home/search/information-review deferred-snapshot consistency & query budgets. |
| **Wave 6: Frontend (`Operator`, `Admin`, `Central`), Shared UI & Handwritten Contracts** | `apps/web/src/{app,admin,central,shared,workflows}/`, `packages/ui/`, **handwritten** `packages/contracts/src/{client,workflows}.ts` & `package.json`, `style.css`, Vite configs | Hosted session renewal/step-up overlays, maintenance & degraded-module UX; Admin MFA/recovery/storage-alert/unit-observation UI; handwritten contract adapters & hosted runtime parity; CSRF & problem-envelope errors; unfinished-form/blocked-draft recovery; money/overage/unit previews matching backend authority; double-submit & cache invalidation; `flushSync` filter resets; XSS check, keyboard/ARIA & theme/responsive fidelity. |
| **Wave 7: Deployment, Containers, Scripts, Tests & Docs Drift** | `application/deploy/`, `application/scripts/`, `application/demo/`, root configs, targeted test suite audit (`server/**/tests`, `web/tests*`, `scripts/tests`), active docs & `manual/` | Non-root UID/GID, read-only rootfs, dropped caps, AppArmor/seccomp; Caddy exact host/method allowlists; `operator_backup_runner.py`, `epm-r2-cred-issuer`, `epm-blob-proxy`, and GC/systemd units; `docker restart=no`; `set -euo pipefail`, quoting, pre-restart backup guards & `SMOKE-01`..`SMOKE-05` gates in rollout scripts; wheel packaging & three-dist hygiene; weak/overly-mocked tests on P0/P1 flows; drift in `ARCHITECTURE.md`, `docs/database/`, `docs/hosting/operations/`, and `manual/`. |

---

## 4. Cross-Cutting 10-Point Audit Checklist

Apply to every wave:

1. **Module boundary isolation:** No cross-module SQLAlchemy ORM/table/repository imports; cross-module calls go through protocols wired in `bootstrap/`.
2. **Transaction, snapshot & locking discipline:** Writes use `IMMEDIATE` transactions with lifecycle/revision/capacity checks inside the boundary; composite reads use one deferred snapshot + one captured UTC `asOf`; zero transactions held across HTTP/network calls.
3. **Idempotency, revisions & command history:** Mutating commands check displayed revisions, compute canonical `semantic_hash`, replay immutable original results before current-state validation, return `409` on changed-payload key reuse, and satisfy `SpecAuditScope` / `validate_command_chain`.
4. **Money & time invariants:** Integer USD cents only (zero `float`); business dates in owning Property IANA timezone; event timestamps in aware UTC.
5. **Security, auth & data-boundary hygiene:** Fail-closed Origin/Host/CSRF/session/revocation; `SO_PEERCRED` + Ed25519 relays; secrets/keys/DEKs/tokens excluded from exports, logs, and web bundles; authorized business records and verified evidence hashes preserved across backup/restore.
6. **Greenfield persistence & data integrity:** Exact schema & `docs/database/` parity, Tier 1/Tier 2 integrity + `workspace_audit` parity, verified backup/restore, and fail-closed rejection of unsupported schemas without silent resets (per [PROJECT_LIFECYCLE.md](../PROJECT_LIFECYCLE.md)).
7. **Query budgets & performance:** Zero N+1 loops in list/summary/Home/Admin directory queries; bounded pagination; indexes match actual filter/sort predicates.
8. **Failure handling & startup resilience:** Non-fatal startup diagnostics degrade cleanly without crash-looping while auth/security/corrupt-DB boundaries fail closed; DB rollbacks clean up staged file publications (`rollback_lease`).
9. **Frontend contract, runtime parity & accessibility:** Generated types respected without unsafe casts; handwritten adapters checked against hosted Admin/Operator/Central matrices; synchronous filter resets; cache invalidation & double-submit guards; no raw enum leaks; keyboard/ARIA intact.
10. **Operational & release safety:** Container restarts/upgrades enforce fresh verified off-host backups (`operator_backup_runner.py` / `admin-recovery.sqlite`); hosted deployments gate on `SMOKE-01`–`SMOKE-05` ([Hosted Operator Post-Deploy Smoke Design](../active/HOSTED_OPERATOR_POST_DEPLOY_SMOKE_DESIGN.md)); shell scripts quote paths, fail on error, and avoid partial states.

---

## 5. Execution & Checkpointing Pattern

1. **Generate the run manifest:** Record target branch/SHA and partition `git ls-files application/` into ~8–20K LOC slices across Waves 1–7.
2. **Run Phase 0 once:** Capture mechanical checks, artifact hygiene, static sweeps, and collection-only test inventory.
3. **Fan out wave by wave:** Run 2–3 slices in parallel with read-only `research` subagents (each brief receives the pinned SHA, exact file manifest, Phase 0 hits, owning architecture docs, 10-point checklist, and `P0`–`P3` rubric).
4. **Verify & deduplicate:** Coordinator independently verifies every `P0`/`P1` in source code, assigns `W<N>-<NN>` IDs, and writes each wave's `*_COMMENTS.txt`.
5. **Synthesize & triage:** Write `FULL_REVIEW_<YYYY-MM-DD>_MASTER_SUMMARY.txt` with pinned SHAs, original severity counts vs current dispositions, and prioritized remediation batches before making code edits.
6. **Keep deployment checks separate:** Live pre-restart backups, production image startup, live backup capture, and `SMOKE-01`–`SMOKE-05` canary runs belong to release execution, never to static code review.
