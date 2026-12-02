# Pilot 0 cohort release preflight

**Date** December 2, 2026 (Pacific)  
**Candidate** `pilot0-20261202-5f9fa5d9-release-findings` (`sha256:0964bd80e773e5c21ddf58f977069825baadb5583026d194e4c88d96c025830d`)

[Prior Demo A release results](live-interaction-test-results-2026-12-02-release-findings.md) · [Cohort remediation checkpoint](../active/DEMO_A_FRESH_RELEASE_REMEDIATION_2026-12-01.md#cohort-promotion-preflight)

## Demo A live smoke checks

All five cases passed against [Demo A](https://demo-a.epmdemo.xyz/) on the candidate image in one serial run. The suite verified expected HTTP responses, observed no unexpected browser console or server errors, and completed cleanup of its labeled synthetic records.

| ID | Workflow | Result |
| --- | --- | --- |
| SMOKE-01 | Hosted boundary, session, settings and SPA fallback | Pass |
| SMOKE-02 | Home, search and overview read parity | Pass |
| SMOKE-03 | Tenant draft recovery, lease draft lifecycle and cleanup | Pass |
| SMOKE-04 | Expense lifecycle, reporting parity and logical storage | Pass |
| SMOKE-05 | Maintenance, appointment scheduling, Home calendar and cleanup | Pass |

## Qualification and cohort decision

The nine repository image and schema cases passed. The exact-image gate used read-only SQLite backups of the active stores in host memory. Each image validated the copies in a temporary network-isolated container.

| Workspace | Candidate business | Candidate access | Candidate recovery | Current serving image |
| --- | --- | --- | --- | --- |
| Demo A | Pass | Pass | Pass | Candidate |
| Demo C | Fail | Pass | Pass | Prior image validated all three stores |
| WWJDF | Fail | Pass | Pass | Prior image validated all three stores |

### COHORT-01 · Existing business constraints differ at the same revision

1. Confirm the exact running Demo A image and take temporary, consistent SQLite copies of the active Demo C and WWJDF stores.
2. Run the candidate's packaged `validate_latest_schema` against each copied business database.
3. Compare the `operator_recovery_records` form-key `CHECK` with the candidate metadata and validate the same copy with its current image.

**Expected** The candidate validates both retained workspaces without changing a store or losing unfinished forms.

**Actual** Both databases carry `0001_initial_schema`. The candidate requires `lease.correct_start_date` in the recovery-record form-key constraint. Both retained stores reject that key. The candidate raised `ProductSchemaError` with `Operator checks are incompatible.` The current image validated the same copies. This was an offline schema check with no HTTP or browser console response.

**Cleanup** The temporary containers and in-memory snapshots were removed. No fleet restart, catalog change, image removal, or backup deletion was attempted.
