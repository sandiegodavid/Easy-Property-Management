# DATA-004 — Implementation checkpoint

[Design](DATA-004_DESIGN.md) · [CSV contract](DATA-004_CSV_CONTRACT.md) · [Active index](README.md)

Tracks per-slice delivery, validation evidence, and persistent independent `Review` verdicts on branch `CSV-export`.

## Slice progress

| Slice | Scope | Commit(s) | Review verdict | Notes |
| --- | --- | --- | --- | --- |
| A1 | Registry, selection graph, frozen v1 contract, exclusions, privacy fixtures and module ownership | `d6a2b1dd` → `27c578ca` | **APPROVED** (`8/8` resolved, `0` open, `0` regressed) | Frozen v1.0 contract (50 datasets), 118-table live schema coverage, live-SQLite nullability alignment, build-time `ExportRegistry`, selection/dependency/Tier 2 withholding, deterministic privacy policy; 14 tests green. |
| A2 | Operational store, state transitions, audit, retention, lifecycle fences and startup reconciliation | `2bf8144c` → `3685ef0c` | **APPROVED** (`8/8` resolved, `0` open, `0` regressed) | `exports.sqlite` (`HostedStore.EXPORTS`, `exports_0001_initial`), 5 tables + terminal/dataset/audit triggers, `ExportsStore`, fences, reconciliation, retention + legal hold, shared `validate_exports_records` + `workspace_audit` coverage, schema docs; 56 tests green. |
| A3 | Role, verification and admission receipt integration, standalone isolation, status and download authorization | `80916bda` → `952d5147` | **APPROVED** (`7/7` resolved, `0` open, `0` regressed) | `workspace.export.csv` Primary-only capability, `export_admission_receipts` & `export_download_grants` in `access.sqlite` (+ cleanup, portable exclusions, schema validation & docs), `ExportAuthorizationService`, `HostedExportAuthAdapter`, `StandaloneExportAuthAdapter`; 93 tests + frontend checks green. |
| A4 | Worker, snapshot and deadline ports, host reservations, cancellation, shutdown and query budgets | `ed10abdc` → `015f7924` | **APPROVED** (`6/6` resolved, `0` open, `0` regressed) | `SupervisedExportWorker` (`ExportInterruptedError`/`finalize_interrupted`, post-seal orphan sweep, reservation sync, queue drain), `SQLiteSnapshotPort` (deferred query-only + strict read-only SQL allowlist + throttled progress handler), `FileHostCapacityManager`; 40 tests green. |
| A5 | Streaming serializer, field policies, malicious cell fixtures and independent parser round trips | `4cb9e72b` → `ed6d59a4` | **APPROVED** (`4/4` resolved, `0` open, `0` regressed) | `formatting.py` (all 14 `FieldKind` policies, exact USD/percent/date/UTC/DST local time, formula neutralization, privacy/disclosure integration, binary/control rejection), `csv_serializer.py` (UTF-8 BOM, CRLF, RFC 4180 writer w/ failure poisoning, bounds, validated inventory CSV) & `privacy.py` UUID-safe Luhn scan; 68 tests green. |
| A6 | Encrypted staging, validation, README and inventory, atomic publication, authorized delivery and cleanup | `dd480af6` → `1dce06a7` | **APPROVED** (`6/6` resolved, `0` open, `0` regressed) | `package_docs.py`, `encrypted_spool.py` (fixed-stride AES-256-GCM + O(1) RFC 4180 ZIP verifier w/o 128 KiB cap), `package_executor.py` (safe CODE tokens, ref completeness, multi-level pruning, bounded warnings), `delivery.py` (`ManagedDownloadIterator`, 2-stream cap, 5-min grace, instant revocation, `CleanupRetryScheduler` w/ `CLEANUP_FAILED` audit); 74 tests green. |
| A7 | Portfolio, ownership, occupancy and availability projections | `fdcaf0f7` → `a7084c0a` | **APPROVED** (`6/6` resolved, `0` open, `0` regressed) | `portfolio/infrastructure/export_readers.py` (5 keyset-paginated readers w/ SQLite tuple seeks, SQL historical lower-bound pruning, date-bounded chunked status lookups, required-only reader minimization & timezone-aware UTC validation); 77 tests green. |
| A8 | Parties, contacts, owners, tenants, providers and referenced members | `1e03b645` → `84e50cbc` | **APPROVED** (`4/4` resolved, `0` open, `0` regressed) | Module-owned readers across `parties`, `portfolio` (`people/owners`), `tenants`, `vendors` (8 datasets), and `operator` (`people/workspace_members`) + shared `reader_helpers.py` (`assert_modules_readable`, `warning_extractor`); SQL-only `identification_recorded`, timezone-exact owners, opt-in `disclosure_required` & privacy enforcement, minimal parents; 79 tests green. |
| A9 | Leases, participants, terms, charges, renewal and termination | `1e067917` → `7f78a73d` | **APPROVED** (`4/4` resolved, `0` open, `0` regressed) | `leases/infrastructure/export_readers.py` (all 8 Leases datasets) + `package_executor.py` unneeded-parent fix (`A9-01`), single-query joined term lookup & SQL historical charge pruning (`A9-02`), holdover+scheduled gap preservation (`A9-03`), explicit `*_unsigned` proposal labels, inclusive dates & deep required-only closure; 83 tests green. |
| A10 | Consolidated Money, independent totals, financial failure isolation and cross-module fixtures | `85185650` → `0f2fedd3` | **APPROVED** (`4/4` resolved, `0` open, `0` regressed) | `finance/infrastructure/export_money_rows.py`, `export_reconciliation.py`, `export_readers.py`: all 12 consolidated `money/financial_activity.csv` activity types, guarded `LEFT JOIN parties` (`A10-03`), exact-cents per-account (`A10-02`) & portfolio reconciliation against `MoneySummaryService` (`summary_on_snapshot`) across <=3,660-day windows and <=100 property batches, extended orphan/non-USD & deposit-funding integrity checks (`A10-01`), zero vs unavailable, partial-ZIP isolation & all 7 Section 5 fixtures; 88 tests green. |
| A11 | Settings selection, preview, acknowledgements, fresh verification, permission states and generated API integration | `f06dbdde` → `45022069` | **APPROVED** (`7/7` resolved, `0` open, `0` regressed) | `WorkspaceExportsService`, `LazyWorkspaceExportsRuntime` (standalone & real hosted destination w/ startup reconciliation & dynamic README), strict Pydantic v2 API router & OpenAPI generated contracts, `/settings/data/export` React UI (`CsvExportSettings`, permission states, Release A Core banner, tri-state checkboxes, provider opt-in, preview/acknowledgements, same-tab/popup step-up & standalone confirmation); 94 export tests + 18 hosted tests + full frontend build green. |
| A12 | Progress, cancel, navigation, retry, results, recent exports, download, expiry and deletion | `e9007f45` → `46f13ce7` | **APPROVED** (`6/6` resolved, `0` open, `0` regressed) | `csv-export-storage.ts`, `csv-export-api.ts`, `csv-export-panels.tsx`, `csv-export-shell-link.tsx`, `csv-export.tsx`, `shell.tsx`, `style.css` + Playwright suite (`csv-export.spec.ts`): live polling decoupled from inspected history, cancel + publication-race handling, uncertain-submission `/by-key/{key}` recovery, multi-tab sync, quiet Primary-only shell status link, partial warning + catalog-refreshing Retry failed categories / Export everything again, reconciled Money summary, explicit-click download & download step-up, live expiry refresh, native `<dialog>` delete confirmation w/ focus management, and Recent exports; 5/5 Playwright tests + full build green. |
| A13 | Admin incident controls, capacity alerts, revocation, backup exclusions, expiry policy and support instructions | `ebf980b9` → `63844129` | **APPROVED** (`5/5` resolved, `0` open, `0` regressed) | `ExportIncidentControlService`, `store_admin.py`, Host Agent `IdentityRelay` (`InspectExports`/`ExecuteExportsIncidentAction`), Admin router (`/api/admin/operators/{id}/exports` & `/actions` w/ dual audit & DDL-exact `reasonCode`/prefix validation), exact SQL `COUNT(*)` live counts, direct `queued -> canceled` & `409 applied=false` no-ops, unified `restore_generation` fencing vs sync, atomic in-tx revocation + hook isolation, ~60s ±10s periodic sweep, `spool.key`/`.epmb` exclusions & `csv-export-incidents.md`; 131 tests green. |
| A14 | **Release A** qualification gate (core matrix, spreadsheet, performance, manual & browser/a11y evidence) | `cf8d12b4` → `00e7276f` | **APPROVED** (`3/3` resolved, `0` open, `0` regressed) | `test_a14_release_a_qualification.py` (empty/single/custom/all-Core, invalid matrix, raw-ZIP/history privacy canary scan, mid-export concurrent WAL snapshot isolation, 10/50/100-unit scale `0.21s`/`0.26s`/`0.29s` with flat `73` SQL queries & zero N+1, Unicode/formula/DST/leading-zero/exclusive-end round-trips, 2-slot host cap), `csv-export.spec.ts` (Core banner, Count unavailable, reuse sensitive reset, desktop + 320px mobile, light/dark themes, 0 `axe-core` critical/serious violations), and `manual/` operator documentation (`data-and-recovery.md`, `settings-and-ai.md`, `README.md`). |
| B1 | Maintenance projections & Settings coverage | 96f67b71, 690ef475 | APPROVED (0 open, 0 regressed) | `maintenance/infrastructure/export_readers.py` (all 7 Maintenance readers: `issues`, `cost_contexts`, `quotes`, `assignments`, `appointments`, `work_journal`, `issue_expenses`), incremental `active_categories` support in `selection.py`/`registry.py`, live Settings wiring in `runtime_factory.py` + `csv-export.tsx` (fixing `owners`/`reviews` labels & operational coverage heading), and `test_b1_maintenance_projections.py` + Playwright Settings picker test; 113 export tests + 7 Playwright tests green. |
| B2 | Inspections, tasks, communications, concerns & information reviews | a0644ef4, a12d212d | APPROVED (0 open, 0 regressed) | 14 operational datasets and Settings privacy choices |
| B3 | Document metadata & links | 43bdb208, b89d628c | APPROVED (0 open, 0 regressed) | Logical metadata, link policies and parent closure |
| B4 | Release B qualification | d9ec10b5, 79337583 | APPROVED (0 open, 0 regressed) | Mixed Release B matrix, Core regression, manual and support |

## Slice A1 details

- **Deliverables:**
  - `application/apps/server/app/modules/exports/domain/models.py`: frozen v1.0 descriptors, `DisclosureOptions`, `NormalizedExportPlan`, `BlockedDatasetPlan`, typed domain errors.
  - `application/apps/server/app/modules/exports/domain/contract_v1_core.py`, `contract_v1_operations.py`, `contract_v1.py`: all 11 categories and 50 datasets matching `DATA-004_CSV_CONTRACT.md`, canonical `SUMMARY_COLUMNS`, disclaimers, module ownership allowlists, and `frozen_contract_digest`.
  - `application/apps/server/app/modules/exports/domain/exclusions.py`: explicit classification for all 53 excluded business/platform tables, prohibited entity link types, prohibited control stores, and live-schema coverage classifier.
  - `application/apps/server/app/modules/exports/domain/privacy.py`: field disclosure evaluator (including required-only parent rows and unsent communication draft/content intersection), public URL validator, masked payment reference validator, and non-echoing deterministic sensitive-pattern scanner.
  - `application/apps/server/app/modules/exports/domain/selection.py`: selection validation, minimal parent-only dependency expansion, disclosure applicability enforcement, Tier 2 `read_blocked` withholding with orphan dependency pruning, and `selection_digest`.
  - `application/apps/server/app/modules/exports/application/ports.py`, `registry.py`: consumer-neutral `DatasetReaderPort` / `DatasetValidatorPort` protocols and build-time validated `ExportRegistry`.
  - `application/apps/server/app/modules/exports/tests/test_a1_contract_and_registry.py`, `test_a1_selection_and_privacy.py`.
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A1; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check apps/server/app/modules/exports` — passed (`0` errors)
  - `.venv/bin/ruff format --check apps/server/app/modules/exports` — passed (`17 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -v` — passed (`14 passed`)
- **Review trail:** [DATA_004_SLICE_A1_d6a2b1dd_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A1_d6a2b1dd_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A1_d6a2b1dd_REVIEW_RESPONSE.txt)

## Slice A2 details

- **Deliverables:**
  - `application/database/exports-migrations/` (`alembic.ini`, `env.py`, `versions/exports_0001_initial.py`) and `HostedStore.EXPORTS` in `application/apps/server/app/platform/schema_resources.py`: 5-table private operational store (`export_meta`, `export_operations`, `export_datasets`, `export_events`, `export_transient_results`) with scoped idempotency, single-active-per-workspace partial unique index, terminal/artifact/expiry/delete/append-only triggers.
  - `application/apps/server/app/modules/exports/domain/lifecycle.py`: lifecycle enums, retention/quota constants, non-reversible scoped request-key fingerprinting, and forbidden-metadata-key guard.
  - `application/apps/server/app/modules/exports/infrastructure/schema_validation.py` + `hosted_access/infrastructure/schema_validation.py` + `app/workspace_audit.py`: shared read-only `validate_exports_records` validator wired into both runtime `validate_schema` and `python -m app.workspace_audit --exports-db`.
  - `application/apps/server/app/modules/exports/infrastructure/store_models.py`, `store_sql.py`, `store_maintenance.py`, `store.py`: `ExportsStore` transactional admission/replay/conflict, quotas, atomic publication, cancellation, deletion, member/generation fences, emergency suspension, startup reconciliation, 30-day compaction, and 12-month retention purge respecting `legal_hold`.
  - Database documentation: `docs/database/operator-exports.md`, `docs/database/overview.md`, `docs/database/schema-resources.md`.
  - Tests: `application/apps/server/app/modules/exports/tests/test_a2_operational_store.py`.
- **Workspace audit impact:** Added `HostedStore.EXPORTS` to the shared validator registry (`validate_identity_records` → `validate_exports_records`) and added read-only `--exports-db` / `exports_db` support to `workspace_audit.py`; tested both valid and tampered/forbidden-metadata `exports.sqlite` snapshots.
- **Validation:**
  - `.venv/bin/ruff check` + `ruff format --check` on all changed Python files — passed (`31 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ apps/server/app/platform/tests/test_schema_resources.py apps/server/app/platform/tests/test_workspace_audit.py -v` — passed (`56 passed, 13 skipped`)
- **Review trail:** [DATA_004_SLICE_A2_2bf8144c_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A2_2bf8144c_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A2_2bf8144c_REVIEW_RESPONSE.txt)

## Slice A3 details

- **Deliverables:**
  - `application/apps/server/app/modules/hosted_access/domain/capabilities.py` & `application/apps/web/src/app/capabilities.ts`: added `Capability.WORKSPACE_EXPORT_CSV = "workspace.export.csv"` (Primary-only in hosted roles, distinct from `workspace.export.full`, granted in `LOCAL_CAPABILITIES`).
  - `application/database/hosted-access-migrations/versions/access_0001_initial.py`, `hosted_access/infrastructure/identity_cleanup.py`, `hosted_access/infrastructure/schema_validation.py`, `workspace/infrastructure/portable_export.py`, `platform/tests/test_access_schema.py`, `docs/database/overview.md`, `docs/database/operator-access.md`: added `export_admission_receipts` and `export_download_grants` with immutability/revocation/lifetime constraints, cleanup rules, portable backup exclusions, and shared record validation.
  - `application/apps/server/app/modules/exports/application/store_ports.py` & `authorization.py`: `ExportsStorePort`, `ExportAuthPort`, 9-field step-up challenge hash, `ExportAuthorizationService` (cross-store lost-response lookup → receipt resume → fresh verification → idempotent admission, owner-scoped status/cancel/delete, download authorization with reactivation deadline cap and mandatory audit).
  - `application/apps/server/app/modules/exports/infrastructure/hosted_auth.py` & `standalone_auth.py`: `HostedExportAuthAdapter` (Destination `access.sqlite` + `SourceSessions` Google+MFA step-up, atomic receipt + 5-min same-session download grant, session/member/workspace revocation, subscription window & Tier 1/maintenance checks) and `StandaloneExportAuthAdapter` (local confirmation, hard-blocked on hosted destinations).
  - Tests: `application/apps/server/app/modules/exports/tests/test_a3_authorization.py`.
- **Workspace audit impact:** Extended `hosted_access/infrastructure/schema_validation.py` (`_source_relationships`) to validate `export_admission_receipts` and `export_download_grants` ownership, consumed challenge binding, and session-member alignment; covered by both `validate_schema(HostedStore.HOSTED_ACCESS)` and `workspace_audit`.
- **Validation:**
  - `.venv/bin/ruff check` + `ruff format --check` on all changed Python files — passed (`31 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `npm run lint && npm run format:check && npm run typecheck` — passed (`298 source files`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ apps/server/app/platform/tests/test_access_schema.py apps/server/app/modules/hosted_access/tests/test_sec_002_slice1.py apps/server/app/platform/tests/test_workspace_audit.py -v` — passed (`93 passed`)
- **Review trail:** [DATA_004_SLICE_A3_80916bda_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A3_80916bda_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A3_80916bda_REVIEW_RESPONSE.txt)

## Slice A4 details

- **Deliverables:**
  - `application/apps/server/app/modules/exports/application/worker_ports.py`: `DeadlineBudget` (120 s total, 60 s pinned read, 5/15/30 s observation checkpoints), `QueryBudgetTracker` (per-dataset & total N+1 caps), `SnapshotReadHandle`, `StagedExportResult`, `SealedExportArtifact`, `ActiveSlotLease`, `HostCapacityPort`, `SnapshotPort`, `ExportJobExecutorPort`, `WorkerStorePort`, and typed worker errors.
  - `application/apps/server/app/modules/exports/infrastructure/host_capacity.py`: `FileHostCapacityManager` — non-blocking kernel `fcntl.flock` crash-released active generation slots (`.slot-<n>.lock`, default 2) + durable atomic byte reservations (`.res-<op_id>.json`) enforced against both 2 GiB spool budget and free disk headroom (`os.statvfs`), with `reduce_reservation()`, `release_reservation()`, and `list_reservation_operation_ids()`.
  - `application/apps/server/app/modules/exports/infrastructure/snapshot_runner.py`: `SQLiteSnapshotPort` — query-only deferred SQLite transaction (`read_only=True`, `PRAGMA query_only=1`, no attached DBs, `workspace_metadata.workspace_id` check), `sqlite_deadline` + WAL growth ceiling + disk headroom + read-only SQL statement guard & `QueryBudgetTracker` hook, and ≤ 2 pre-pin busy retries with jitter inside deadline (zero retries post-pin).
  - `application/apps/server/app/modules/exports/application/worker.py`: `SupervisedExportWorker` — single background worker thread off the event loop per workspace, bounded pre-pin slot retry, two-phase execution releasing the pinned business read transaction before sealing, heartbeat/cancel/generation/authority guards, staging-verified reservation reduction on publish, reservation retention on unverified cleanup, and clean `shutdown()`.
  - `application/apps/server/app/modules/exports/tests/test_a4_worker_snapshot_capacity.py`.
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A4; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check apps/server/app/modules/exports` — passed (`0` errors)
  - `.venv/bin/ruff format --check apps/server/app/modules/exports` — passed (`34 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -v` — passed (`40 passed`)
- **Review trail:** [DATA_004_SLICE_A4_ed10abdc_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A4_ed10abdc_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A4_ed10abdc_REVIEW_RESPONSE.txt)

## Slice A5 details

- **Deliverables:**
  - `application/apps/server/app/modules/exports/domain/formatting.py`: all 14 `FieldKind` formatters (`BOOL` `TRUE`/`FALSE`, exact `INT`/`DECIMAL`/`MONEY`/`PERCENT` rejecting float/NaN/>2dp, ISO `DATE` + inclusive `derive_last_included_on`, `UTC_TIMESTAMP` `Z`, `LOCAL_DATETIME` + IANA `TIMEZONE` + DST-safe `format_local_datetime_from_utc`), deterministic formula-injection neutralization (`neutralize_formula_cell` preserving original text with leading `'`, preserving negative typed money as numeric), invalid binary/control/surrogate rejection without echoing values, privacy & disclosure integration, and Excel 32,767-char `oversized_cell` warning without truncation.
  - `application/apps/server/app/modules/exports/domain/csv_serializer.py`: streaming RFC 4180 `StreamingCsvDatasetWriter` (UTF-8 BOM, CRLF, header-only zero-row output, strict declared-column allowlist, 1,000,000-row per-CSV cap, cumulative `PackageByteBudget` 512 MiB cap) and `serialize_inventory_csv` for `export_summary.csv`.
  - `application/apps/server/app/modules/exports/domain/privacy.py`: tightened `_CARD_CANDIDATE_PATTERN` boundary (`(?<![0-9A-Za-z-])\d(?:[ -]?\d){12,18}(?![0-9A-Za-z-])`) so all-digit canonical UUIDs never false-positive as Luhn payment cards while real card numbers remain blocked.
  - `application/apps/server/app/modules/exports/tests/test_a5_serializer_and_roundtrip.py`: malicious formula/control/breakout fixtures, DST/money/percent/date tests, disclosure & privacy warning/failure tests, and independent RFC 4180 + stdlib `csv.reader` round trips.
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A5; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check apps/server/app/modules/exports` — passed (`0` errors)
  - `.venv/bin/ruff format --check apps/server/app/modules/exports` — passed (`37 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -v` — passed (`68 passed`)
- **Review trail:** [DATA_004_SLICE_A5_4cb9e72b_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A5_4cb9e72b_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A5_4cb9e72b_REVIEW_RESPONSE.txt)

## Slice A6 details

- **Deliverables:**
  - `application/apps/server/app/modules/exports/domain/package_docs.py`: `build_download_filename()` (`Stedana-Export-[PARTIAL-]YYYY-MM-DD-HHMMSS-UTC.zip`), `InventoryRow`, `FinancialSummarySection`, `ExportPackageSummary`, and `render_readme_txt()` (COMPLETE/PARTIAL header, disclaimers, file/column dictionary, reconciled Money summary only on success, spreadsheet import guidance).
  - `application/apps/server/app/modules/exports/application/spool_ports.py`: consumer-neutral `EncryptedSpoolPort`, `DeliveryStorePort`, `ZipEntryExpectation`, `SealedSpoolArtifact`.
  - `application/apps/server/app/modules/exports/infrastructure/encrypted_spool.py`: `EncryptedExportSpool` — fixed-stride chunked AES-256-GCM (`EPMEXP01`) with `0o600`/`O_NOFOLLOW` opaque files, ephemeral per-operation staging keys, per-artifact HKDF-SHA256 derived keys, zero-plaintext streaming ZIP sealing (`<= 128 MiB`), O(1)-memory `_EncryptedSeekableReader` post-seal ZIP/CRC32/inventory/BOM/header/row-count verification, atomic `os.replace`, AEAD summary encryption, and verified cleanup.
  - `application/apps/server/app/modules/exports/application/package_executor.py`: `ExportPackageExecutor` implementing `ExportJobExecutorPort` (children-before-parents execution, failure isolation & dependent skipping, orphan required-parent pruning, Money summary built inside the same snapshot, ZIP sealing after read-lock release).
  - `application/apps/server/app/modules/exports/application/delivery.py` & `infrastructure/store.py` (`get_transient_result`): `ExportDeliveryService` (strict `no-store`/`nosniff` ZIP headers, 2-concurrent-download cap, O(1) pre-stream integrity/missing check -> 410 `unavailable`, 5-min active stream grace across natural expiry, instant revocation/deletion/reactivation override, `STREAM_COMPLETED` / `STREAM_ABORTED` / `STREAM_UNKNOWN_DELIVERY` audit) & `CleanupRetryScheduler` (exponential backoff + jitter, reader deferral, reservation retention until verified cleanup).
  - `application/apps/server/app/modules/exports/tests/test_a6_staging_package_delivery_cleanup.py`.
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A6; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check apps/server/app/modules/exports` — passed (`0` errors)
  - `.venv/bin/ruff format --check apps/server/app/modules/exports` — passed (`43 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`74 passed`)
- **Review trail:** [DATA_004_SLICE_A6_dd480af6_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A6_dd480af6_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A6_dd480af6_REVIEW_RESPONSE.txt)

## Slice A7 details

- **Deliverables:**
  - `application/apps/server/app/modules/portfolio/infrastructure/export_readers.py`: module-owned keyset-paginated readers (`PropertiesExportReader`, `SpacesExportReader`, `PropertyOwnershipsExportReader`, `SpaceOccupancyExportReader`, `SpaceAvailabilityExportReader`, `build_portfolio_export_readers()`) operating strictly on the caller-owned pinned SQLite read connection with byte-bounded batching (`max_batch_rows` / `max_batch_bytes`), zero N+1 queries, per-property IANA local-day timeline evaluation (`local_date_at_export`, `occupancy_at_export`, `availability_at_export`, `state_at_export`, `last_included_on`), exact basis-point percentage formatting, archived-stock retention, historical/cancelled/superseded exclusion, and minimal required-only parent subsets.
  - `application/apps/server/app/modules/exports/tests/test_a7_portfolio_projections.py`.
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A7; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check apps/server/app/modules/portfolio/infrastructure/export_readers.py apps/server/app/modules/exports` — passed (`0` errors)
  - `.venv/bin/ruff format --check apps/server/app/modules/portfolio/infrastructure/export_readers.py apps/server/app/modules/exports` — passed (`45 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`77 passed`)
- **Review trail:** [DATA_004_SLICE_A7_fdcaf0f7_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A7_fdcaf0f7_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A7_fdcaf0f7_REVIEW_RESPONSE.txt)

## Slice A8 details

- **Deliverables:**
  - `application/apps/server/app/modules/exports/application/reader_helpers.py`: shared pure-Python timezone-aware UTC parsing, conservative SQL lower-bound helper, byte-bounded batch splitter, and ID chunking helper (reused by Portfolio and all Slice A8+ readers).
  - `application/apps/server/app/modules/parties/infrastructure/export_readers.py`: `PartiesExportReader` & `PartyContactsExportReader` (including roleless & archived parties, stored display values, extensions, primary flags).
  - `application/apps/server/app/modules/portfolio/infrastructure/export_readers.py`: added `OwnersExportReader` (`people/owners`) deriving distinct client owners from current/scheduled ownerships on each property's local calendar day.
  - `application/apps/server/app/modules/tenants/infrastructure/export_readers.py`: `TenantsExportReader` (`people/tenants`) computing `identification_recorded` strictly in SQL (`json_array_length(official_ids_json) > 0`) without selecting raw official IDs.
  - `application/apps/server/app/modules/vendors/infrastructure/export_readers.py`: all 8 Provider readers (`providers`, `provider_categories`, `provider_category_assignments`, `provider_services`, `provider_service_areas`, `provider_work_history`, opt-in `provider_references`, opt-in `provider_reputation_links`) with SQLite tuple keyset pagination, required-only parent minimization, `read_blocked_modules` guard on optional `properties` join, and explicit opt-in disclosure enforcement.
  - `application/apps/server/app/modules/operator/infrastructure/export_readers.py`: `WorkspaceMembersExportReader` (`people/workspace_members`, strictly references-only from `workspace_member_profiles`).
  - `application/apps/server/app/modules/exports/tests/test_a8_people_projections.py`.
- **Review trail:** [DATA_004_SLICE_A8_1e03b645_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A8_1e03b645_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A8_1e03b645_REVIEW_RESPONSE.txt)
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A8; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check` & `ruff format --check` on all changed Python files — passed (`7 files already formatted`, `0` errors)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`79 passed`)

## Slice A9 details

- **Deliverables:**
  - `application/apps/server/app/modules/leases/infrastructure/export_readers.py`: all 8 Milestone A Leases projection readers (`LeasesExportReader`, `LeaseTermsExportReader`, `RecurringChargesExportReader`, `LeaseParticipantsExportReader`, `LeaseOperatingNotesExportReader`, `RenewalOptionsExportReader`, `TerminationCasesExportReader`, `TerminationProposalsExportReader`) with SQLite tuple keyset pagination, required-only parent minimization, timezone-exact current/scheduled/final/draft term classification, eligible-term recurring charge filtering, non-superseded operating notes with `workspace_member_profiles` attribution and `operator`-blocked warning fallback, explicit unsigned proposal status labels (`pending_unsigned`, `rejected_unsigned`, etc.), and verbatim inclusive move-out / rent-responsibility dates.
  - `application/apps/server/app/modules/exports/tests/test_a9_leases_projections.py`.
- **Review trail:** [DATA_004_SLICE_A9_1e067917_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A9_1e067917_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A9_1e067917_REVIEW_RESPONSE.txt)
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A9; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check` & `ruff format --check` on all changed Python files — passed (`3 files already formatted`, `0` errors)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`83 passed`)

## Slice A10 details

- **Deliverables:**
  - `application/apps/server/app/modules/finance/infrastructure/export_money_rows.py`: set-based extractors for all 12 consolidated `money/financial_activity.csv` activity types (`rent_due`, `fee_assessed`, `rent_received`, `fee_received`, `scheduled_check`, `expense_paid`, `expense_refunded`, `deposit_received`, `deposit_refunded`, `deposit_credit`, `deposit_deduction`, `deposit_transfer`) with exact-cents `MoneyExportAccumulator`, internal vs external deposit-funded fee handling, verified owner-report context, `operator_coverage_reviews` annotation, optional `parties`-blocked warning fallback, and strict exclusion of voids/NSF/draft settlements/raw freeform references.
  - `application/apps/server/app/modules/finance/infrastructure/export_reconciliation.py`: independent same-snapshot reconciler invoking Finance's `SQLiteMoneyReadTransaction` + `summary_on_snapshot` + `outstanding_totals` partitioned into disjoint <=3,660-day inclusive local-date windows and <=100 explicit property batches (including archived properties), deduplicating point-in-time balances once per property batch, verifying transfer cancellation, per-account positive/negative obligations, unapplied credits, scheduled rent & checks, and building `FinancialSummarySection` only when every check matches in exact cents.
  - `application/apps/server/app/modules/finance/infrastructure/export_readers.py`: `MoneyExportCoordinator` (with `weakref.finalize` cleanup), `FinancialActivityExportReader`, `MoneyReconciliationValidator`, and `build_finance_export_components`.
  - `application/apps/server/app/modules/exports/tests/test_a10_money_projections.py`.
- **Review trail:** [DATA_004_SLICE_A10_85185650_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A10_85185650_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A10_85185650_REVIEW_RESPONSE.txt)
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A10; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check` & `ruff format --check` on all 4 changed Python files — passed (`4 files already formatted`, `0` errors)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`88 passed`)

## Slice A11 details

- **Deliverables:**
  - `application/apps/server/app/modules/exports/application/service.py` (+ `authorization.py` `authenticate_primary`, `store_ports.py` `get_latest_reusable_selection` / `get_transient_result`): `WorkspaceExportsService` coordinating catalog, preview + best-effort estimates, step-up challenge initiation, idempotent admission, by-key lookup, recent list, detail + decrypted transient summary, cancel, download streaming, and deletion + cleanup scheduling.
  - `application/apps/server/app/modules/exports/infrastructure/runtime_factory.py`: `SQLiteExportCountEstimator` (read-only, never opens read-blocked modules), `build_release_a_registry()` (all 27 Core readers + Money validator), and `LazyWorkspaceExportsRuntime` (zero disk/SQLite work during `create_app()` / OpenAPI generation).
  - `application/apps/server/app/modules/exports/api/schemas.py` & `router.py`: strict Pydantic v2 contracts and `_BoundedExportRoute` enforcing hosted origin/CSRF/64 KiB body caps before JSON parsing, mounted under `/api/hosted/exports` in `bootstrap/api.py` (standalone + shutdown) and `hosted_access/infrastructure/operator_identity_runtime.py` (`DestinationHTTP` + `_register_operator_tools` + shutdown).
  - Regenerated `application/packages/contracts/openapi.json` and `application/packages/contracts/src/generated/*` via `npm run contracts:generate`.
  - `application/apps/web/src/app/csv-export-api.ts` & `csv-export.tsx`, wired into `shell.tsx` (`/settings/data/export`), `hosted-settings.tsx` ("Export CSV" beside encrypted `.epmb` archive), `preferences.tsx`, and `style.css`: Primary vs Administrator vs Editor/Reader permission states, Core records Release A banner + Milestone B list, native tri-state category checkboxes, descriptions/dependencies, applicable sensitive options, "Reuse last selection" resetting sensitive switches, Review step with `"Count unavailable"`, disclaimers & separate sensitive acknowledgement, stale verification invalidation on edit, session-scoped choice preservation, hosted step-up flow + standalone local confirmation, and admission status.
  - `application/apps/server/app/modules/exports/tests/test_a11_api_and_contracts.py`.
- **Workspace audit impact:** No database schema or runtime persistence validation rules changed in Slice A11; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check` & `ruff format --check` on all changed Python files — passed (`0` errors)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `.venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`94 passed`)
  - `PYTHONPATH=. .venv/bin/pytest apps/server/app/modules/hosted_access/tests/test_sec_002_slice1.py apps/server/app/modules/hosted_access/tests/test_sec_002_slice2.py -q` — passed (`18 passed`)
  - `npm run contracts:check && npm run lint && npm run format:check && npm run typecheck && npm run build` — passed (`300 source files`, `0` warnings)
- **Review trail:** [DATA_004_SLICE_A11_f06dbdde_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A11_f06dbdde_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A11_f06dbdde_REVIEW_RESPONSE.txt)

## Slice A12 details

- **Deliverables:**
  - `application/apps/web/src/app/csv-export-api.ts`: added `cancelCsvExport`, `beginDownloadChallenge`, `downloadCsvExportArtifact` (explicit click download with `Content-Disposition` filename extraction and `outcomeUnknown` network-drop detection), `deleteCsvExportArtifact`, and cross-tab `broadcastExportSync` (`CSV_EXPORT_SYNC_CHANNEL`).
  - `application/apps/web/src/app/csv-export-panels.tsx`: `ActiveExportProgressPanel` (Queued / Preparing records / Checking files / Canceling with zero invented percentages and Cancel action), `ExportResultInspectionPanel` (persistent partial warning banner, snapshot time with zone, included options, warnings, reconciled Money summary only when available, responsive file outcomes table, explicit click download with "Download started" + hosted fresh download step-up panel, Retry failed categories & Export everything again resetting disclosures, expiry display), `RecentExportsPanel` (last 10, newest first, sanitized history), and `DeleteServerCopyDialog` (native modal `<dialog>` via `showModal()`, safe "Keep server copy" initial focus, `returnValue` reset).
  - `application/apps/web/src/app/csv-export-shell-link.tsx` & `shell.tsx`: quiet, accessible `CsvExportShellStatus` link mounted in the app shell strictly for the initiating Primary / standalone owner (zero API calls for Admin/Editor/Reader).
  - `application/apps/web/src/app/csv-export.tsx` & `style.css`: wired live polling, cancel & publication-race handling, uncertain-submission recovery via `GET /by-key/{key}`, cross-tab `BroadcastChannel` + window-focus sync, live expiry auto-refresh, download step-up (popup, same-tab redirect, manual fallback), responsive 320px table collapse, and mandatory `dialog:modal`/`dialog::backdrop` scroll containment.
  - `application/apps/web/component-tests/csv-export.html`, `csv-export-fixture.tsx`, `csv-export.spec.ts`.
- **Workspace audit impact:** Frontend-only slice; no database schema or runtime persistence validation rules changed.
- **Validation:**
  - `npm run contracts:check && npm run lint && npm run format:check && npm run typecheck && npm run build` — passed (`305 source files`, `0` warnings)
  - `npx playwright test --config playwright.components.config.ts apps/web/component-tests/csv-export.spec.ts` — passed (`5 passed`)
- **Review trail:** [DATA_004_SLICE_A12_e9007f45_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A12_e9007f45_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A12_e9007f45_REVIEW_RESPONSE.txt)

## Slice A13 details

- **Deliverables:**
  - `application/apps/server/app/modules/exports/application/incident_controls.py` & `infrastructure/store_admin.py` + `store.py` + `service.py`: strictly sanitized `AdminOperationView` & `AdminExportStatusSummary` (zero totals/filenames/selections/PII), validated prefix support-reference lookup (`^[0-9a-fA-F-]{1,36}$`, no `LIKE` wildcards) with exact workspace-wide SQL `COUNT(*)` live counts, capacity `>= 80%` alert, cleanup backlog alert, 15-min denial (`>= 5`) and failure (`>= 3`) spike alerts, mandatory DDL-aligned reason-code validation (`^[a-z][a-z0-9_]{2,63}$`), direct `queued -> canceled` transition releasing slot/bytes, and audited `cancel`, `invalidate`, `retry_cleanup`, `suspend`, `resume` actions (returning `409 applied=false` on no-ops).
  - `application/apps/server/app/modules/exports/application/delivery.py`: added `signal_session_revoked(session_id)` so ordinary single-session sign-out aborts only that session's active download stream while leaving validly admitted jobs and other Primary sessions intact.
  - `application/apps/server/app/modules/exports/infrastructure/runtime_factory.py`: wired `ExportIncidentControlService`, hosted `authority_checker` for `SupervisedExportWorker` (bound to `access_meta.restore_generation`), `has_existing_store()`, `run_periodic_sweep_if_existing()`, `revoke_session()`, `fence_member()`, `fence_workspace_operations()`, and `sync_workspace_generation()`.
  - `application/apps/server/app/modules/hosted_access/application/handoff_channel.py`, `infrastructure/handoff_channel.py`, `host_agent/infrastructure/identity_relay.py`, `hosted_access/infrastructure/operator_identity_runtime.py`, and `hosted_admin/api/router.py`: wired end-to-end Admin incident relay (`GET /api/admin/operators/{operator_id}/exports` & `POST /api/admin/operators/{operator_id}/exports/actions` with dual audit in `exports.sqlite` and `admin_audit`), empty-store zero-touch inspection, and ~60s ±10s jittered periodic sweep task in both hosted (`_exports_sweep_loop`) and standalone (`bootstrap/api.py` `_standalone_exports_lifespan` / `_standalone_exports_sweeper`).
  - `application/apps/server/app/modules/hosted_access/infrastructure/source_lifecycle.py` & `team_service.py`: atomic in-tx revocation of `export_download_grants` and `export_admission_receipts` + post-commit fencing across single-session sign-out, sign-out everywhere, member removal, Primary ownership transfer (even with `revoke_outgoing_other_sessions=False`), and workspace disable/rebind/drain/restore/break-glass.
  - `application/apps/server/app/modules/workspace/infrastructure/portable_export.py`: added `"spool.key"` to `_FORBIDDEN_ARCHIVE_FILENAMES` alongside `exports.sqlite` and `_FORBIDDEN_EXPORT_TABLES`.
  - `docs/hosting/operations/csv-export-incidents.md` & `docs/hosting/operations/README.md`: complete support runbook (stop/resume admissions, lookup by support reference, inspect safe telemetry without opening archives, revoke/drain/retry cleanup, confirm released capacity, verify independent recovery before closing, never ask operator for ZIP).
  - `application/apps/server/app/modules/exports/tests/test_a13_incidents_revocation_exclusions.py`.
- **Workspace audit impact:** No database schema or persistence validation rules changed in Slice A13; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check` & `ruff format --check` on all 16 changed Python files — passed (`0` errors, `16 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `PYTHONPATH=.:apps/server .venv/bin/pytest apps/server/app/modules/exports/tests/ apps/server/app/modules/host_agent/tests/test_identity_relay.py apps/server/app/modules/hosted_access/tests/test_sec_002_slice1.py apps/server/app/modules/hosted_access/tests/test_sec_002_slice2.py apps/server/app/modules/hosted_admin/tests/test_admin_lite_http.py -q` — passed (`131 passed`)
  - `PYTHONPATH=.:apps/server .venv/bin/pytest apps/server/app/modules/exports/tests/test_a13_incidents_revocation_exclusions.py -v` — passed (`7 passed`)
- **Review trail:** [DATA_004_SLICE_A13_ebf980b9_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A13_ebf980b9_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A13_ebf980b9_REVIEW_RESPONSE.txt)

## Slice A14 details — Release A Qualification Gate

- **Deliverables:**
  - `application/apps/server/app/modules/exports/tests/test_a14_release_a_qualification.py`:
    - **Core validation matrix & invalid combinations:** empty workspace header-only CSVs, single-type selection (`["portfolio/properties"]` verifying exact 3-file ZIP, deterministic order & SQLite count reconciliation), multi-role Party (Owner + Tenant + Provider), archived property/space, scheduled prepaid check & negative expense, custom selection minimal parent-only closure (`leases/leases` + `money/financial_activity` excludes unrequested `people/parties`), plus invalid combination rejection (`422` on empty/unknown/duplicate/Milestone B/inapplicable disclosures; `409` on stale format version `0.9`).
    - **Privacy scan:** inspects raw ZIP entry bytes, parsed CSV cells, and Recent exports API JSON proving zero leakage of seeded `PRIVATE-NOTE-CANARY-*`, `PROVIDER-REF-CANARY`, or financial totals in retained history.
    - **Concurrency & snapshot isolation:** fires a concurrent SQLite WAL write (mutating property display name + inserting a `$999.00` rent receipt) immediately after `open_pinned_snapshot` pins the read transaction, proving the ZIP and reconciled Money summary reflect strictly the pre-edit snapshot (`Rent received: 7500.00`, zero phantom edits).
    - **10 / 50 / 100-unit scale & query-budget qualification:**
      - `10` units (all 27 Core datasets): `0.21s` (`< 5.0s`), `73` SQL queries
      - `50` units (all 27 Core datasets): `0.26s` (`< 15.0s`), `73` SQL queries
      - `100` units (all 27 Core datasets): `0.29s` (`< 30.0s`), `73` SQL queries
      - Constant `O(datasets)` query count (`73` across 10x portfolio growth, zero N+1) + verified 2-slot host concurrency cap (`ExportCapacityExhaustedError`).
    - **Automated spreadsheet compatibility round-trip (CI):** independent stdlib `zipfile` + `csv.reader` verification of UTF-8 BOM, CRLF line terminators, Unicode (`Café — 東京`), embedded newlines, quotes, leading-zero postal codes (`02138`), DST-aware `time_zone` / `local_date_at_export` (`America/New_York` vs `America/Los_Angeles`) and `archived_at_utc` (`2026-03-08T07:30:00Z`), exclusive end dates with inclusive `last_included_on`, formula neutralization (`'=...`, `'+...`), negative money (`-50.00`), provider reference opt-in, and `export_summary.csv` inventory. *(Note: interactive manual import spot-checks in desktop Excel Windows/Mac and Google Sheets with synthetic data remain a manual pre-rollout sign-off step per `DATA-004_DESIGN.md` §9.)*
  - `application/apps/web/component-tests/csv-export.spec.ts`: added Release A browser & accessibility acceptance test verifying visible `"Core records"` scope notice & Milestone B outstanding list, `"Count unavailable"` resilience with usable `Prepare export` action, unconditional `"Reuse last selection"` resetting sensitive switches (`Include private internal notes`), desktop (`1280x800`) + 320px mobile (`<= 4px` overflow) layout, both Light & Dark themes, keyboard focus, and **0 critical/serious `axe-core` WCAG 2A/2AA violations**.
  - `manual/data-and-recovery.md`, `manual/settings-and-ai.md`, `manual/README.md`: documented **Export CSV (spreadsheet copy)** under **Settings → Data & Backup** alongside encrypted `.epmb` backups, Release A "Core records" scope & Milestone B roadmap, Primary-only vs standalone roles, sensitive disclosures, verification/expiry/deletion (**Download export ZIP** / **Download partial export**), and never attaching CSV ZIPs to support requests.
- **Review trail:** [DATA_004_SLICE_A14_cf8d12b4_REVIEW_COMMENTS.txt](../pending_code_review_comments/DATA_004_SLICE_A14_cf8d12b4_REVIEW_COMMENTS.txt) · [Response](../pending_code_review_comments/DATA_004_SLICE_A14_cf8d12b4_REVIEW_RESPONSE.txt)
- **Workspace audit impact:** No database schema or persistence validation rules changed in Slice A14; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check` & `ruff format --check` on `test_a14_release_a_qualification.py` — passed (`All checks passed!`, `1 file already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `PYTHONPATH=.:apps/server .venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`107 passed`)
  - `npm run lint && npm run format:check && npm run typecheck && npm run build` — passed (`0` warnings)
  - `npx playwright test --config playwright.components.config.ts apps/web/component-tests/csv-export.spec.ts` — passed (`6 passed`)

## Slice B1 details — Maintenance projections & Settings coverage

- **Deliverables:**
  - `application/apps/server/app/modules/maintenance/infrastructure/export_readers.py`: module-owned keyset-paginated readers for all 7 Maintenance datasets (`maintenance/issues`, `maintenance/cost_contexts`, `maintenance/quotes`, `maintenance/assignments`, `maintenance/appointments`, `maintenance/work_journal`, `maintenance/issue_expenses`), with minimal required-only parent projection (`maintenance/issues`), non-void/unreplaced filtering (`cost_contexts`, `quotes`, `assignments`), latest-effective journal correction resolution (`entry_kind = corrected_entry_kind` for winning corrections), DST-exact local datetimes, Tier 2 `read_blocked_modules` guards on optional `portfolio`/`parties` enrichments with `optional_enrichment_unavailable` warnings, and exact `quote` status derivation (`active`/`expired`/`declined`/`withdrawn`).
  - `application/apps/server/app/modules/exports/domain/selection.py` & `application/apps/server/app/modules/exports/application/registry.py`: added validated `active_categories` support so Milestone B categories activate cleanly per slice while keeping remaining categories visibly listed under `outstanding_milestone_b_categories` and `coverage_scope = "core_records"` until Release B qualification.
  - `application/apps/server/app/modules/exports/infrastructure/runtime_factory.py`: added Maintenance `_COUNT_SQL_BY_DATASET` estimates matching reader predicates, preserved `build_release_a_registry()`, and added `build_runtime_registry()` activating Maintenance in Settings with `require_readers=True`.
  - `application/apps/web/src/app/csv-export.tsx`: aligned `formatMilestoneCategoryName` with contract keys (`owners` → `"Owner concerns"`, `reviews` → `"Information reviews"`) and updated the coverage heading when Milestone B operational categories are partially available.
  - `application/apps/server/app/modules/exports/tests/test_b1_maintenance_projections.py` & `application/apps/web/component-tests/csv-export.spec.ts`: end-to-end tests covering all 7 datasets, privacy suppression/opt-in, superseded/void exclusions, required-only parent closure, Money-failure isolation for `issue_expenses`, SQLite-authorizer proof that read-blocked `portfolio`/`parties` tables are never opened, Settings HTTP catalog/preview/admit/download, and Playwright Maintenance picker/dependencies/labels.
- **Workspace audit impact:** No database schema or persistence validation rules changed in Slice B1; `workspace_audit` requires no change in this slice.
- **Validation:**
  - `.venv/bin/ruff check` & `ruff format --check` on all changed Python files — passed (`All checks passed!`, `7 files already formatted`)
  - `.venv/bin/python scripts/check_module_complexity.py` — passed (`Module findings {}`)
  - `PYTHONPATH=.:apps/server .venv/bin/pytest apps/server/app/modules/exports/tests/ -q` — passed (`112 passed`)
  - `npm run contracts:check && npm run lint && npm run format:check && npm run typecheck && npm run build` — passed (`0` warnings)
  - `npx playwright test --config playwright.components.config.ts apps/web/component-tests/csv-export.spec.ts` — passed (`7 passed`)

### B1 review fixes — 2026-12-30

[Response](../pending_code_review_comments/DATA_004_SLICE_B1_96f67b71_REVIEW_RESPONSE.txt) covers orphan references, quote time zone warnings and package coverage. All 113 export tests passed including six B1 tests. Ruff lint, format and module complexity passed.

Independent GPT-6.3 Astra Medium re-review of 690ef475 — APPROVED (0 open, 0 regressed). [Review](../pending_code_review_comments/DATA_004_SLICE_B1_96f67b71_REVIEW_COMMENTS.txt).

## B2 — operational records

Settings exposes seven inspection files, tasks and reminders, three communication files, concerns and information reviews. Estimates use the same visibility predicates as the snapshot. Communication content and draft eligibility are independent. Hidden targets lose both their ID and label. Reminder-only and observation-only packages exercise minimal parent closure. Review actors stay blank because the business table has no member attribution.

Tests exercise real SQLite snapshots, ZIP output, local all-day dates, hidden draft references, deleted tasks, latest reviews, read-blocked enrichments and separate Settings switches. No DDL, stored validation or audit rule changes.

Validation passed — 115 export tests, Ruff lint and formatting, module complexity, frontend lint, format, typecheck, build and eight CSV Playwright tests. Vite warned about the 582.84 kB index chunk.

[B2 fixes](../pending_code_review_comments/DATA_004_SLICE_B2_a0644ef4_REVIEW_RESPONSE.txt) — current coverage evidence and dates, prepaid checks and participant validation. 117 export tests passed.

## B3 — document metadata and references

Settings exposes logical documents and permitted links. Selecting links alone supplies only the referenced file parents. Original filenames require explicit document selection and private notes. Unlinked logical records remain eligible. Files linked only to excluded targets are withheld. The projection applies owner-defined purposes and version predicates, retains permitted archived links and uses last recorded storage state or unknown. It has no evidence-store dependency.

The SQLite authorizer test prohibits hash, locator and blocked target reads. Shared digest fixtures retain separate logical records. Attribution remains limited to directly resolved lease note authors (A9 regression), with no inferred review member or member roster. No schema or stored validation changes. Release B qualification remains a separate gate.

Validation passed — 119 export tests, two focused Files tests, nine CSV Playwright tests, Ruff lint and formatting, module complexity, frontend lint, formatting, typecheck and build. Vite reported the 582.89 kB index warning.

[B3 fixes](../pending_code_review_comments/DATA_004_SLICE_B3_43bdb208_REVIEW_RESPONSE.txt) — MIME parameter removal, financial target eligibility and a single link scan. 121 export tests passed.

## B4 — Release B qualification

The [operator manual](../../manual/data-and-recovery.md#export-csv-spreadsheet-copy) and [support runbook](../hosting/operations/csv-export-incidents.md#5-full-records-and-partial-exports) now cover Full records. Full refers to catalog availability. It does not guarantee every source was selected or successfully exported.

| Evidence | Scope |
| --- | --- |
| B4 mixed ZIP | All 16 combinations of private notes, provider references, message content and drafts. Independent CSV parser, BOM and CRLF, contract headers, inventory counts, key uniqueness, operational ordering, raw entry privacy canaries and ZIP integrity. |
| Empty and custom | Fresh stores retain built-in provider categories. A blocked Finance run preserves independent work and minimal parents. A new operation in the same store retries only Money after a new receipt. The first inventory remains unchanged. |
| B4 scale | 10/50/100 Core fixture units plus the Maintenance fixture and 100/500/1,000 extra journal entries. Single runs took 0.513/0.457/0.805 seconds and 107/108/109 snapshot SQL calls. These are local regression checks, not production p95 or memory measurements. |
| Release A regression | Export module tests retain authorization, replay, rollback, cancellation, WAL consistency, financial reconciliation, partial failure, expiry, incident response, backup exclusion and recovery coverage. |
| Settings | CSV component suite covers role boundaries, cancellation, retry, expiry, disclosure reset, mobile layout, both themes, automated accessibility, independent message switches and filename consent. |
| Data integrity | No schema or persisted validation changes. No new workspace audit rule. |

**Before rollout** retain A14's manual spreadsheet sign-off. Import synthetic UTF-8 CSVs in Excel on Windows and macOS and in Google Sheets. Check leading zeros as text, Unicode, embedded lines, signed money, local dates and inert formula-like titles. Confirm keyboard and screen-reader announcements through completion and partial download. Record client versions and outcomes before enabling rollout. No live deployment or customer data was used.

Validation — 142 export tests and nine Settings Playwright tests passed. Ruff lint, format and module complexity passed. Excel for Mac timed out opening the synthetic CSV and checking the sample workbook. Its import and close state are unverified. Windows Excel, Google Sheets and manual screen-reader checks remain unsigned.

[B4 review fixes](../pending_code_review_comments/DATA_004_SLICE_B4_d9ec10b5_REVIEW_RESPONSE.txt) add populated privacy fixtures, independent SQL relationship checks and a two-workspace test on one host budget. Both slots were held during a property rename, lease edit and new receipt. Writer latency was 0.23 ms with 41,232 bytes of WAL growth and zero busy errors. Both archives retained the original labels, lease ends and USD 7,500.00 rent total. This is one local run.

After review fixes, all 143 export tests passed. Ruff lint, format and module complexity passed.

Independent GPT-6.3 Astra Medium [B4 re-review](../pending_code_review_comments/DATA_004_SLICE_B4_d9ec10b5_REVIEW_COMMENTS.txt) approved 79337583 with zero open and zero regressed findings. The reviewer also ran all 22 B4 tests successfully. Implementation review is complete. Manual client acceptance remains open before rollout.
