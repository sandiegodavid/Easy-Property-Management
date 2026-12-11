# Full Codebase Review Plan

- **Status:** Review and master summary complete on 2026-12-12. Named follow-ups closed. The independent W0 check tracks remaining complexity debt. Production checks remain deployment gates.
- **Date:** 2026-12-09
- **Baseline Revision:** `hosted_mvp` @ `a515cff4` (clean working tree)
- **Owning Index:** [Active designs and remaining work](README.md)
- **Reference Authorities:**
  - [Application Architecture](../ARCHITECTURE.md)
  - [Hosted MVP Live Architecture (`H01–H06`)](../hosting/ARCHITECTURE.md)
  - [Persistence, Transactions & Portable Validation](../platform/persistence.md)
  - [Shared Command History](../platform/command-history.md)
  - [API Contracts](../platform/api-contracts.md)
  - [Local Transport, Secrets & Disclosure](../platform/security-and-audit.md)
  - [Frontend Architecture](../ui/frontend-architecture.md)
  - [Database Schema Master](../database/overview.md)
  - [Project Lifecycle & Migration Policy](../PROJECT_LIFECYCLE.md)
  - [Implementation Quality Policy](../CODE_QUALITY.md)

---

## 1. Objective & Scope

Perform a structured, risk-ordered, end-to-end audit of the entire Easy Property Management (Stedana) codebase to surface actionable defects across security, data integrity, financial correctness, transaction/idempotency invariants, frontend fidelity, operational safety, and test effectiveness.

### Codebase Inventory (as of `a515cff4`)

Measured across `application/` excluding build/dependency artifacts (`node_modules`, `.venv`, `dist`, `admin_build`, `central_build`, caches):

| Layer | Files | Lines | Review Approach |
| --- | ---: | ---: | --- |
| Backend hosted & security modules (`hosted_access`, `host_agent`, `hosted_admin`, `hosted_recovery`) | 160 | 35,261 | Full line-by-line security & invariant audit (Wave 1) |
| Backend platform, bootstrap, root & database (`platform/`, `bootstrap/`, `hosted_candidates/`, `database/`) | 103 | 18,230 | Full audit of engine, migrations, locks, integrity & wiring (Wave 2) |
| Backend core business modules (18 modules under `apps/server/app/modules/`) | 484 | 122,073 | Full audit grouped by domain coupling & risk (Waves 2B–5) |
| Frontend apps & shared UI (`apps/web/src/`, `packages/ui/`) | 185 | 83,529 | Full audit of shell, auth/recovery, shared hooks & workflows (Wave 6) |
| Deployment, host services, scripts & demo (`deploy/`, `scripts/`, `demo/`, root configs) | 113 | 34,750 | Full audit of Docker, gateway, systemd/sandbox & rollout scripts (Wave 7) |
| Automated tests (`server/**/tests`, `web/tests*`, `web/component-tests`, `scripts/tests`) | 335 | 135,461 | Coverage-gap & test-quality audit targeted at P0/P1 invariants (Wave 7B + per-wave checks) |
| Generated OpenAPI contracts (`packages/contracts/`) | 7 | 159,438 | Verified via `npm run contracts:check` only (not hand-reviewed) |
| **Total (`application/`)** | **1,388** | **588,743** | **429,305 handwritten LOC across 1,381 files** |

> **Note:** An additional 1-line `modules/__init__.py` accounts for the 1-file difference in the subtotal above.

### Explicit Exclusions

- **No code modifications during review:** This plan produces review findings only; fixes happen in prioritized remediation batches after triage.
- **Generated artifacts:** `packages/contracts/src/generated/`, `dist/`, `admin_build/`, `central_build/`, and lockfiles are validated via build/check commands rather than line-by-line reading.
- **Archived docs:** `docs/archive/` is historical record and out of scope except when active docs contain broken links into it.

---

## 2. Review Principles, Severity Rubric & Output Artifacts

### Review Rules (per [AGENTS.md](../../AGENTS.md))

1. **Actionable findings only:** Report real defects, invariant violations, security risks, race conditions, data-loss hazards, or verifiable coverage/doc-drift gaps. Do not report formatting/style nits already enforced by Ruff/ESLint/Prettier, speculative refactors, or praise.
2. **Exact provenance:** Every finding must include priority (`P0`–`P3`), module/boundary, exact `file:line` references, concrete failure mode or exploit path, and concise remediation direction.
3. **Zero-false-positive gate on `P0`/`P1`:** Every `P0` and `P1` candidate must be independently verified against its full call chain and existing tests before it is recorded.
4. **Plain-text deliverables:** Save wave reports in `docs/pending_code_review_comments/` as plain text (`FULL_REVIEW_<YYYY-MM-DD>_W<N>_<AREA>_COMMENTS.txt`), plus a consolidated master summary (`FULL_REVIEW_<YYYY-MM-DD>_MASTER_SUMMARY.txt`). Remediation later pairs each report with a `*_REVIEW_RESPONSE.txt`, and follow-up re-reviews track each finding as `resolved`, `still open`, or `regressed`.

### Severity Rubric

| Priority | Definition | Examples |
| --- | --- | --- |
| **P0** | Critical / ship-blocker: silent data corruption or loss, auth/origin/CSRF/tenant isolation bypass, secret/R2/KMS leak, broken backup/restore, irrecoverable migration/startup crash, wrong financial ledger or double collection. | Cross-operator prefix access, unauthenticated write route, broken money arithmetic, restore clobbering live DB, silent rollback failure. |
| **P1** | High: transaction/atomicity gap, idempotency/retry violation, state-machine invariant bypass, unhandled runtime crash on real operator flow, N+1 or unbounded memory/query hazard, unsafe rollout/backup script. | Missing `IMMEDIATE` transaction boundary, changed-payload replay returning `200` instead of `409`, missing pre-restart backup guard, race condition on concurrent requests. |
| **P2** | Medium: edge-case domain mismatch, stale UI state/form recovery defect, API/schema/doc drift, missing negative test on a critical boundary, high-complexity hotspot hiding latent bugs. | Filter reset race, stale React query cache after mutation, schema dictionary mismatch against DDL, missing rollback/idempotency test. |
| **P3** | Low: minor UX/copy/accessibility issue, dead code or unreachable route/flag, minor runbook inconsistency. | Raw lowercase enum label, unused helper/endpoint, stale doc anchor. |

---

## 3. Phase 0 — Automated Pre-Flight Baseline

Run all mechanical checks **before** manual wave reviews so reviewers start with a verified signal map and do not spend review effort on lint/type/contract drift.

| Check | Command (from `application/`) | What It Captures |
| --- | --- | --- |
| Python lint & format | `ruff check .` and `ruff format --check .` | Baseline Ruff compliance across all Python code. |
| **Module complexity heatmap (read-only)** | `ruff check --isolated --select C90,PLR0912,PLR0915,PLR0913 --config pyproject.toml apps/server/app/modules` | Identifies the highest-complexity functions currently masked by `[tool.ruff.lint.per-file-ignores]` on `apps/server/app/modules/**/*.py` so Waves 1–5 prioritize deep inspection there. |
| Frontend lint, format, typecheck | `npm run check` (`lint`, `format:check`, `typecheck`) | ESLint (`recommendedTypeChecked`, `react-hooks`, `jsx-a11y`), Prettier, and strict TypeScript across all 267+ files. |
| OpenAPI contract drift | `npm run contracts:check` | Confirms generated TypeScript contracts match live FastAPI schema with zero drift. |
| Multi-app bundle builds | `npm run build && npm run build:admin && npm run build:central` | Verifies Operator, Admin, and Central builds succeed cleanly with no leaked source maps/env files. |
| Static invariant sweeps | Targeted `rg` / AST script (read-only) | (1) Cross-module ORM/repository imports violating `ARCHITECTURE.md`; (2) raw SQL / f-string SQL interpolation; (3) `float()` / floating-point money usage; (4) naive `datetime.now()` / `date.today()` calls bypassing Property timezone or explicit `asOf`; (5) hardcoded secrets / token / credential patterns; (6) `docs/database/` table/column parity vs `application/database/` DDL. |
| Dependency & test baseline | `pytest` summary + Playwright smoke/component summary (scoped per user confirmation) | Captures any currently failing, skipped, or quarantined tests before manual audit begins. |

**Phase 0 Deliverable:** `docs/pending_code_review_comments/FULL_REVIEW_<YYYY-MM-DD>_W0_BASELINE_COMMENTS.txt` (automated gate output + complexity hotspot list + static sweep findings).

[Phase 0 remediation and validation](../pending_code_review_comments/FULL_REVIEW_2026-12-09_W0_BASELINE_REVIEW_RESPONSE.txt) records the resolved ORM boundaries and Operator route split, the twelve hotspot refactors, and follow-up validation. The [quality checks](../CODE_QUALITY.md#python) now include an independent complexity comparison.

---

## 4. Risk-Ordered Review Waves (Waves 1–7)

Each wave is partitioned into **bounded slices of ~8–20K handwritten LOC** so every reviewer operates within a high-precision context window without skimming. Slices within a wave can run in parallel.

### Wave 1 — Security, Hosted Identity, Containment & Control Plane (~35.3K LOC + platform security)

[Wave 1 remediation and validation](../pending_code_review_comments/FULL_REVIEW_2026-12-09_W1_SECURITY_HOSTED_REVIEW_RESPONSE.txt) records the security fixes and the limits of native runtime qualification.

Highest-blast-radius boundary: authentication, session revocation, cross-operator containment, cryptographic relays, and off-host encrypted recovery.

| Slice | Scope (Paths) | Size | Primary Audit Focus |
| --- | --- | --- | --- |
| **1A: Identity, Sessions & Local/Hosted Transport** | `apps/server/app/modules/hosted_access/` (79f / 15.9K LOC), `platform/browser_transport.py`, `hosted_security_headers.py`, `hosted_logging.py`, `secrets.py`, `web_delivery.py` | ~17.5K LOC | Loopback Host/Origin validation & fail-closed null/foreign origins; `X-EPM-Local-Client` never treated as hosted auth; `__Host-` cookies, CSRF, 30-day session ceiling, 14-day proof freshness, 5-min revocation fail-closed (`503`) without false revocation; 32-session atomic cap; Firebase handoff & CSP exceptions (`/__/auth/handler`, `/__/auth/iframe`); structured log secret redaction; local vs hosted route registration isolation. |
| **1B: Host Agent, Admin Control Plane & Off-Host Recovery** | `apps/server/app/modules/host_agent/` (48f / 9.4K LOC), `hosted_admin/` (21f / 7.7K LOC), `hosted_recovery/` (12f / 2.3K LOC), `hosted_candidates/` (8f / 0.4K LOC) | ~19.7K LOC | `SO_PEERCRED` UID + Ed25519 signature verification; `StopRegistry` stop-only fail-closed containment; R2 prefix fencing & Cloud KMS DEK wrapping; zero Admin offline decrypt/bypass of operator workspaces; Operator restore step-up (10m/10m/5m TTLs), `incarnation-N` atomic swap & `prior-N` retention; Admin D5 recovery mode (`/run/epm/admin-recovery-authority.json`); idempotency `idempotency_key` + `semantic_hash` (`409` on mismatch); H04 logical storage formula & capacity admission. |

### Wave 2 — Persistence, Migrations, Integrity & Platform Core (~25.2K LOC)

[Wave 2 remediation and validation](../pending_code_review_comments/FULL_REVIEW_2026-12-09_W2_PLATFORM_PERSISTENCE_REVIEW_RESPONSE.txt) records the platform and persistence fixes and their focused checks.

Data durability, brownfield schema safety, startup resilience, command-history integrity, and composition root hygiene.

| Slice | Scope (Paths) | Size | Primary Audit Focus |
| --- | --- | --- | --- |
| **2A: 6 SQLite Stores, Migrations, Locking & Module Integrity** | `application/database/` (13f / 3.7K LOC), `platform/sqlite_engine.py`, `hosted_schema.py`, `product_migrations.py`, `schema_resources.py`, `module_integrity.py`, `remediation_registry.py`, `diagnose_workspace.py`, `remediate_workspace.py`, `locking.py`, `hosted_writer_lock.py`, `hosted_artifacts.py`, `hosted_contracts/`, `hosted_proofs/` | ~11.0K LOC | Exact-schema validation & FK/busy-timeout/Unicode collation setup; brownfield forward-only migration safety (zero silent resets/in-place DDL edits); Tier 1 (DDL) vs Tier 2 (per-module data/command) validation; read-only vs blocked module isolation & startup fail-safe behavior; pre-remediation backup enforcement; writer lock fencing; `docs/database/` parity. |
| **2B: Command History, Bootstrap, Workspace & Audit** | `platform/command_history/`, `attempt_fences.py`, `actor_context.py`, `api_errors.py`, `config.py`, `attention_reads.py`, `context_reads.py`, `metadata_search.py`, `apps/server/app/bootstrap/` (26f / 7.1K LOC), `__main__.py`, `modules/workspace/` (20f / 6.1K LOC), `modules/audit/` (12f / 0.8K LOC) | ~14.2K LOC | `ReceiptAdapter`, `SpecAuditScope` write-time enforcement & `validate_command_chain` invariants; immediate write vs deferred snapshot boundaries; portable encrypted backup/restore (stable IDs, secret exclusion, runtime epoch rotation, minimal recovery mode on corrupt DB); contextual vs global audit disclosure; bootstrap adapter wiring & cross-module boundary enforcement. |

### Wave 3 — Financial Core & Owner Accounting (~33.1K LOC)

Highest business-correctness risk: money math, ledger invariants, deposit accounting, and atomic cross-module financial postings.

| Slice | Scope (Paths) | Size | Primary Audit Focus |
| --- | --- | --- | --- |
| **3A: Rent Ledger, Schedules, Late Fees & Summaries** | `modules/finance/` (rent schedules, charges, adjustments, recurring add-ons, rolling generation, unapplied credit, NSF `FIN-011`, late fees `FIN-009`, cash-flow/reporting queries, shared finance domain/command specs) | ~17.0K LOC | Integer USD-cent arithmetic (zero float drift, rounding, negative/zero edge cases); Property timezone business dates vs UTC event instants & explicit `asOf`; Lease-to-Finance explicit sync (no silent expectation creation); allocation priority, credit replay/void reversal, late-fee idempotency & source-owned explanations; N+1 / query-budget compliance on summaries. |
| **3B: Security Deposits, Expenses, Checks & Owner Accounting** | `modules/finance/` (deposits `FIN-013`, settlements, transfers, refunds, interest, expenses, void/replacement chains, checks, expense categories) + `modules/owner_accounting/` (20f / 2.5K LOC) | ~16.1K LOC | Separation of **collected** (`received + transferred_in`) vs **held** (`max(0, collected - transferred_out)`) across both predecessor & successor leases; overage confirmation gates; settlement refund/deficiency math & zero-dollar closure; expense void/replacement lineage & category restore conflicts; atomic owner-report verification adopting/creating one Finance receipt; `validate_command_chain` & `SpecAuditScope` coverage across all 56 actions. |

Wave 3 remediation was completed on December 12, 2026. The [Finance review response](../pending_code_review_comments/FULL_REVIEW_2026-12-11_W3_FINANCE_REVIEW_RESPONSE.txt) records each finding and the focused validation results.

Wave 4 remediation was completed on December 12, 2026. The [Leasing and evidence review response](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W4_LEASING_EVIDENCE_REVIEW_RESPONSE.txt) records all 17 resolutions and focused validation.

### Wave 4 — Leasing, Portfolio, Identities, Inspections & Evidence (~37.6K LOC)

Core property/contract state machines and managed evidence/file integrity.

| Slice | Scope (Paths) | Size | Primary Audit Focus |
| --- | --- | --- | --- |
| **4A: Portfolio & Leases** | `modules/portfolio/` (37f / 9.5K LOC), `modules/leases/` (36f / 9.8K LOC) | ~19.3K LOC | Property/Space occupancy & availability timelines; atomic Lease-to-Portfolio source-timeline transitions sharing caller connection/transaction/correlation; independent Lease & Space revision guards; renewal/termination/holdover edge cases; ownership share invariants & US postal/address validations. |
| **4B: Parties, Tenants, Inspections, Files & Intake** | `modules/parties/` (17f / 3.1K LOC), `modules/tenants/` (15f / 2.2K LOC), `modules/inspections/` (19f / 4.6K LOC), `modules/files/` (21f / 4.1K LOC), `modules/intake/` (21f / 4.4K LOC) | ~18.3K LOC | Reusable Party contact uniqueness/normalization; Inspection template archive/restore/duplicate & observation evidence lifecycle; File storage integrity (SHA-256 verification, path traversal prevention, safe `Content-Disposition` + `nosniff`, operation-owned rollback leases on physical file publication, S3 version pinning); Intake fail-closed sensitive-read audit before evidence disclosure, import count/size limits (`≤20` files, `≤50 MiB` each, `≤100 MiB` total), and metadata search excluding raw source text. |

### Wave 5 — Operations, Maintenance, Providers, Tasks, Comms & AI Governance (~44.4K LOC)

Operational workflows, bounded operator compositions, command recovery, and AI safety gates.

[Wave 5 remediation and focused validation](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W5_OPERATIONS_REVIEW_RESPONSE.txt) (2026-12-12).

| Slice | Scope (Paths) | Size | Primary Audit Focus |
| --- | --- | --- | --- |
| **5A: Maintenance, Providers & Owner Management** | `modules/maintenance/` (28f / 8.3K LOC), `modules/vendors/` (26f / 6.9K LOC), `modules/owner_management/` (21f / 4.0K LOC) | ~19.2K LOC | Issue/quote/work/appointment lifecycles (task/appointment completion never auto-resolves physical issue); voided-expense replacement links; provider category archive/restore parity & reputation links; owner concern lifecycle & visibility boundaries. |
| **5B: Tasks, Communications, AI Governance & Operator Composition** | `modules/tasks/` (29f / 5.5K LOC), `modules/communications/` (20f / 3.4K LOC), `modules/ai_governance/` (20f / 6.0K LOC), `modules/operator/` (54f / 10.3K LOC) | ~25.2K LOC | Task reminder pending/acknowledged/dismissed/delete invariants; Communications explicit context & disclosure; AI Governance empty production registry verification, redaction/destination disclosure, pause gate never blocking manual workflows; Operator recovery strictly read/prepare-only (never dispatches/authorizes business writes or reconstructs receipts from current state); Home/search/information-review deferred-snapshot consistency & query budgets. |

### Wave 6 — Frontend Applications (`Operator`, `Admin`, `Central`) & Shared UI (~83.5K LOC)

End-to-end client correctness, security, state synchronization, form recovery, and accessibility.

[Wave 6 remediation and focused validation](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W6_FRONTEND_REVIEW_RESPONSE.txt) (2026-12-12).

| Slice | Scope (Paths) | Size | Primary Audit Focus |
| --- | --- | --- | --- |
| **6A: App Shell, Hosted Auth/Recovery, Admin, Central & Shared Layer** | `apps/web/src/app/` (16f / 4.2K LOC), `admin/` (5f / 2.4K LOC), `central/` (2f / 0.4K LOC), `shared/` (39f / 9.2K LOC), `packages/ui/` (10f / 1.0K LOC), `main.tsx`, `style.css` (6.6K LOC), Vite configs | ~23.9K LOC | Hosted session renewal/expiry/step-up overlays; maintenance notice & degraded/recovery-mode UX; Admin MFA & recovery UI; CSRF header & problem-envelope error surfacing; unfinished-form recovery & draft preservation; XSS/unsafe HTML injection check; focus management, keyboard navigation, ARIA & contrast/responsive layout. |
| **6B-1: Financial & Accounting Workflows** | `apps/web/src/workflows/` — Money, Rent, Late Fees, Deposits, Settlements, Expenses, Checks, Owner Reports, Home/Reports | ~20K LOC | Client-side money/overage/settlement previews matching backend authority; double-submit & stale-revision handling; cache invalidation across Money/Leases/Owners; filter reset synchronization (`flushSync` before reset key). |
| **6B-2: Portfolio, Leasing, Tenants & Inspections Workflows** | `apps/web/src/workflows/` — Properties, Spaces, Owners, Tenants, Leases, Renewals, Inspections, Templates, Files | ~20K LOC | Multi-step form validation & draft claim/resume; archive/restore/duplicate flows; evidence upload/preview/archive states; contract type alignment (no unsafe casts / `as unknown`). |
| **6B-3: Operations, Maintenance, Tasks, Intake, Comms & Settings Workflows** | `apps/web/src/workflows/` — Maintenance, Appointments, Providers, Concerns, Tasks, Reminders, Communications, Intake, Search, Settings, AI Settings | ~19.6K LOC | Replacement expense link visibility; future appointment warnings; filter clear & pagination cursor resets; enum/label formatting (no raw lowercase/snake_case leaks); preferences restore-defaults persistence UX; import size validation matching server limits. |

### Wave 7 — Deployment, Infrastructure, Operational Scripts, Test Quality & Docs Drift (~27.3K LOC + 135.5K test LOC)

2026-12-12 — [Wave 7 remediation and focused validation](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W7_DEPLOY_TESTS_REVIEW_RESPONSE.txt).


Production runtime hardening, rollout/backup automation safety, test suite effectiveness, and documentation accuracy.

| Slice | Scope (Paths) | Size | Primary Audit Focus |
| --- | --- | --- | --- |
| **7A: Hosted Deployment, Containers, Gateway & Sandbox** | `application/deploy/hosted-mvp/` (61f / 15.6K LOC — `Dockerfile.operator`, `Dockerfile.admin`, `local-test/`, `gateway/`, `gcp/`, `identity/`, `sandbox/`, `lab/`), `deploy/feedback/`, `deploy/invite-request/` | ~15.7K LOC | Non-root UID/GID, read-only rootfs, dropped capabilities, `no-new-privileges`, AppArmor/seccomp profiles; Caddy exact host/method allowlists & denied internal paths; `operator_backup_runner.py` & `install_services.py` safety; `docker restart=no` systemd ownership; `local-test/Dockerfile` multi-stage build parity vs production Dockerfiles; secret handling (`LoadCredential`, zero credentials baked into images). |
| **7B: Release/Operational Scripts, Demo Seeder, Test Audit & Doc Drift** | `application/scripts/` (29f / 8.7K LOC), `application/demo/` (6f / 3.0K LOC), root config files (15f / 7.5K LOC), targeted audit of backend/frontend/script tests (335f / 135.5K LOC), and key docs/manuals | ~11.6K LOC + test sample | Shell safety in `epm-pilot0-rollout.sh`, `epm-pilot0-add-operator.sh`, `epm-pilot0-transfer-email.sh`, `epm-pilot0-release-cleanup.sh`, `epm-release-*.sh` (`set -euo pipefail`, quoting, pre-restart backup enforcement, idempotent reruns, rollback paths, `SMOKE-01`..`SMOKE-05` gate); wheel packaging exclusions (`pyproject.toml` package-data); test suite audit for weak assertions, overly mocked security/transaction tests, and missing rollback/idempotency/backup-restore tests on P0/P1 flows; drift audit on `ARCHITECTURE.md`, `docs/database/`, `docs/hosting/operations/`, and `manual/`. |

---

## 5. Cross-Cutting Audit Checklist (Applied to Every Wave)

Every reviewer checks their assigned slice against these 10 repository invariants:

1. **Module Boundary Isolation:** No module imports another module's SQLAlchemy ORM models, tables, or repositories; cross-module interaction goes strictly through application protocols wired in `bootstrap/`.
2. **Transaction, Snapshot & Locking Discipline:** Writes use `IMMEDIATE` transactions with lifecycle/revision checks inside the boundary; composite reads use one deferred snapshot + one captured UTC `asOf`; zero transactions held open across HTTP requests.
3. **Idempotency, Revisions & Command History:** Mutating commands validate displayed source revisions, compute canonical `semantic_hash`, replay immutable original output *before* current-state validation, return `409` on key reuse with changed payload, and conform to `SpecAuditScope` / `validate_command_chain`.
4. **Money & Time Invariants:** All money stored/computed as integer USD cents (`int`) and formatted exact decimals (zero `float`); business dates resolved in the owning Property's stored IANA timezone; event timestamps stored as aware UTC instants.
5. **Security, Auth, Transport & Secret Hygiene:** Fail-closed Origin/Host/CSRF/session/revocation checks; `SO_PEERCRED` + Ed25519 on host relays; zero secrets, tokens, DEKs, raw file paths, or workspace content in DB tables, audit logs, structured logs, portable archives, or web bundles.
6. **Brownfield Migration & Data Integrity Safety:** Forward-only migrations preserving all existing IDs, history, and files; Tier 1 vs Tier 2 validation accuracy; no silent DB resets or destructive recovery fallbacks.
7. **Query Budget & Performance:** No N+1 query loops inside list/summary/Home endpoints; bounded pagination/limits; SQLite indexes match actual filter/sort predicates.
8. **Failure Handling & Startup Resilience:** Startup logs non-fatal issues gracefully rather than crash-looping while failing closed on security/auth/corrupt-DB boundaries; DB rollbacks pair with physical file publication cleanup (`rollback_lease`).
9. **Frontend Contract, State & Accessibility Fidelity:** Generated OpenAPI types respected without unsafe casts; URL/filter resets flush synchronously; mutations invalidate all affected views and guard against double-submit; no raw enum strings leaked; keyboard/ARIA/error announcements intact.
10. **Operational & Release Safety:** Container restarts/upgrades require prior verified off-host backup; hosted deployments gate on `SMOKE-01`..`SMOKE-05`; operational shell scripts quote paths, fail on error, and avoid irreversible partial states.

---

## 6. Execution Strategy, Parallelism & Checkpointing

### Recommended Execution Pattern

1. **Phase 0 first (single pass):** Run automated baseline checks and static sweeps; produce the complexity heatmap and static-finding list to feed directly into Wave 1–7 reviewer briefs.
2. **Wave-by-wave parallel fan-out:** Execute 2–3 slices per wave in parallel using read-only `research` subagents (or `/teamwork` / `run_workflow` orchestration). Each reviewer receives:
   - Its exact file list and LOC budget (~10–20K LOC max per reviewer);
   - The relevant Phase 0 complexity hotspots and static sweep hits for its slice;
   - The authoritative design/platform docs for its boundary;
   - The 10-point Cross-Cutting Checklist and `P0`–`P3` rubric.
3. **Coordinator Verification & Deduplication:** After each wave completes:
   - Independently verify every `P0` and `P1` finding in source code (and check whether an existing test already covers or masks it) to eliminate false positives.
   - Deduplicate cross-cutting findings (e.g., a shared helper bug surfaced in multiple modules gets one canonical root-cause finding with all affected call sites listed).
   - Write `docs/pending_code_review_comments/FULL_REVIEW_<YYYY-MM-DD>_W<N>_<AREA>_COMMENTS.txt`.
   - Update the Progress Tracker in Section 7 below and pause/checkpoint cleanly if needed.
4. **Final Synthesis (Post-Wave 7):**
   - Produce `docs/pending_code_review_comments/FULL_REVIEW_<YYYY-MM-DD>_MASTER_SUMMARY.txt` grouping all findings by severity (`P0` → `P3`), cross-cutting theme, and recommended remediation batch order.
   - Present prioritized remediation plan for approval before any code changes begin.

---

## 7. Progress Tracker & Deliverables

| Phase / Wave | Scope | Output File (`docs/pending_code_review_comments/`) | Status | Findings (`P0/P1/P2/P3`) |
| --- | --- | --- | --- | --- |
| **Phase 0** | Automated baseline, complexity heatmap & static sweeps | [FULL_REVIEW_2026-12-09_W0_BASELINE_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-09_W0_BASELINE_COMMENTS.txt) | Done (2026-12-09) | `0 / 0 / 2 / 1` |
| **Wave 1** | Security, Hosted Auth, Host Agent, Admin & Off-Host Recovery (1A–1B) | [FULL_REVIEW_2026-12-09_W1_SECURITY_HOSTED_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-09_W1_SECURITY_HOSTED_COMMENTS.txt) | Done (2026-12-09) | `1 / 4 / 5 / 1` |
| **Wave 2** | Persistence, 6 Stores, Integrity, Command History, Bootstrap, Workspace & Audit (2A–2B) | [FULL_REVIEW_2026-12-09_W2_PLATFORM_PERSISTENCE_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-09_W2_PLATFORM_PERSISTENCE_COMMENTS.txt) | Done (2026-12-09) | `0 / 3 / 3 / 0` |
| **Wave 3** | Finance Core & Owner Accounting (3A–3B) | [FULL_REVIEW_2026-12-11_W3_FINANCE_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-11_W3_FINANCE_COMMENTS.txt) | Done (2026-12-11) | `2 / 12 / 19 / 0` |
| **Wave 4** | Portfolio, Leases, Parties, Tenants, Inspections, Files & Intake (4A–4B) | [FULL_REVIEW_2026-12-12_W4_LEASING_EVIDENCE_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W4_LEASING_EVIDENCE_COMMENTS.txt) | Done (2026-12-12) | `0 / 9 / 8 / 0` |
| **Wave 5** | Maintenance, Providers, Owner Mgmt, Tasks, Comms, AI Gov & Operator (5A–5B) | [FULL_REVIEW_2026-12-12_W5_OPERATIONS_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W5_OPERATIONS_COMMENTS.txt) | Done (2026-12-12) | `0 / 14 / 12 / 1` |
| **Wave 6** | Frontend Apps (`Operator`, `Admin`, `Central`), Shared UI & Workflows (6A–6B) | [FULL_REVIEW_2026-12-12_W6_FRONTEND_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W6_FRONTEND_COMMENTS.txt) | Done (2026-12-12) | `0 / 6 / 21 / 0` |
| **Wave 7** | Deployment, Sandbox, Scripts, Demo, Test Quality & Doc Drift (7A–7B) | [FULL_REVIEW_2026-12-12_W7_DEPLOY_TESTS_COMMENTS.txt](../pending_code_review_comments/FULL_REVIEW_2026-12-12_W7_DEPLOY_TESTS_COMMENTS.txt) | Done (2026-12-12) | `0 / 15 / 9 / 1` |
| **Master** | Cross-wave deduplicated executive summary & remediation roadmap | [Master summary](../pending_code_review_comments/FULL_REVIEW_2026-12-12_MASTER_SUMMARY.txt) | Done (2026-12-12) | `3 / 63 / 79 / 4` |

---

## 8. Confirmed Scope Decisions

1. **Qualification harnesses (`deploy/hosted-mvp/*/qualify_*.py`):** Light pass while reviewing live runtime/deployment scripts deeply.
2. **Test execution in Phase 0:** Static checks + builds + invariant sweeps only (no full `pytest` / Playwright suite upfront).
3. **Pacing & checkpoints:** Run waves sequentially (Phase 0 → Wave 1 → … → Wave 7 → Master Summary), saving each wave's findings file and updating Section 7 status as each wave completes.
4. **Pending legacy review files:** Disregard `FILE-001_REVIEW_COMMENTS.txt` and `SQLITE_SCHEMA_UPGRADE_WORKFLOW_2026-10-31_DESIGN_REVIEW_COMMENTS.txt` during this review.
