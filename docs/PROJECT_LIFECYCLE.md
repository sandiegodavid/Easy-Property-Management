# Project lifecycle

Easy Property Management remains **greenfield** through production qualification of
[AI phase 2](active/ai/delivery-plan.md) — manual message review through approved issue and receipt, independent of Gmail. Hosted Pilot 0 test environments (`stedana.com` / `epmdemo.xyz`) run
invited/disposable workspaces under this policy (still requiring fresh
off-host backups before restarts). Reassess and establish migration, recovery and retention readiness **before any earlier durable customer admission**. No long-lived records may depend on a disposable reset.

## Current development scope

During this greenfield phase, develop against the current single-baseline schema and
format. Do not add legacy compatibility or migration code. New workspaces initialize
from the latest schema baseline.

After AI triage is delivered and before supporting long-lived customer data that must
survive schema upgrades, begin forward-only migration planning using the
[H10 SQLite schema upgrade workflow](hosting/research/SQLITE_SCHEMA_UPGRADE_WORKFLOW_2026-10-31.md).

Database changes still update the executable schema, models, shared validators
(including offline `python -m app.workspace_audit`), and `docs/database/` dictionaries
together. See [database lifecycle and validation](database/lifecycle-and-validation.md).
