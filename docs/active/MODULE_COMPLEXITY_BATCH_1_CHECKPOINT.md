# Batch 1 · Access, recovery and audit

2026-12-13 · Base `c713c39f` · [Plan](MODULE_COMPLEXITY_REMEDIATION_PLAN.md) · [Original definitions and locations](MODULE_COMPLEXITY_INVENTORY.md#1--hosted_access-75-warnings)

## Scope and results

The first six inventory tables identify all 119 affected definitions. Ruff 0.16.10 measured the following counts with the plan's isolated Python 3.14 scan. The scan includes newly extracted functions.

| Rule | Batch before | Batch after | All modules after |
| --- | ---: | ---: | ---: |
| C901 complexity | 53 | 0 | 224 |
| PLR0912 branches | 18 | 0 | 83 |
| PLR0915 statements | 15 | 0 | 59 |
| PLR0913 arguments | 72 | 0 | 244 |
| **Total** | **158** | **0** | **610** |

### 1. Hosted access · 75 → 0

Split Admin sign-in, central sign-in, destination handoff and Operator recovery registration into endpoint groups. Kept origin, proof, cookie and session checks with their routes. Shared the recovery preview dependencies between resume and preview. Exercised cross-browser denial, replay, expiry, revocation, provider failures and the managed draft takeover path.

### 2. Host agent and hosted recovery · 30 + 12 → 0

Separated scoped object and key operations in the backup proxy. Extracted envelope validation and decoding, and unified chunk handling for empty and nonempty inputs. A new round-trip test checks that an empty retained file still gets an authenticated chunk. Tested caller isolation, registration, TLS parsing, manifest integrity, backup readback and retry paths.

### 3. Hosted Admin, workspace and audit · 14 + 20 + 7 → 0

Separated staging, validation, switching and cleanup in the two restore coordinators. Admin prepares its response before committing the switch. Cleanup only takes ownership of a newly created target. A new collision test checks that a pre-existing Admin directory survives. The Operator tests cover preparation rollback, retry, replay, interruption and preservation of prior data. A new post-switch failure test checks the selected workspace, both trees, the recorded failure and the maintenance fence when source binding verification fails. Split audit schema checks and grouped the activity window in a FastAPI dependency.

## Interface notes

Related keyword-only inputs use typed dictionaries with runtime checks for missing and unexpected names. Existing keyword calls retain their spelling and defaults. Python reflection sees a typed keyword group for these arguments. The audit tests exercise both error cases. Internal network and business wiring now use grouped dependencies. The four HTTP redirect handlers explicitly override the standard library signature. No lint thresholds, suppressions, generated contracts or database schemas changed.

## Focused validation

- Backend selection covering the six modules — 647 passed in 225.63 seconds on macOS, with one Linux-only skip. The subsequent restore rerun includes the additional post-switch test and overlaps this selection.
- Final restore rerun — 17 passed on macOS. The native control repair test requires Linux root and passed separately in a disposable, network-disabled Linux container. The container emitted one dependency deprecation warning for OpenTelemetry.
- Playwright — one managed-form takeover test and two shell backup-status tests passed.
- OpenAPI and generated TypeScript comparison passed with `npm run contracts:check`.
- Ruff check and format check passed for all 77 changed Python files. The per-file comparison against `c713c39f` passed. The isolated full module scan still returns nonzero for the 610 remaining warnings in batches 2–5.

No hosted deployment or live workspace was involved. Next is Batch 2, beginning with retained rent-result validation in Finance.
