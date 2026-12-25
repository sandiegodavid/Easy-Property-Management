# Project lifecycle

Easy Property Management remains a **greenfield project** until the AI triage feature
is delivered. Hosted Pilot 0 test environments (`stedana.com` / `epmdemo.xyz`) run
invited/disposable workspaces under this greenfield policy (still requiring fresh
off-host backups before restarts), with no long-lived legacy schemas to migrate yet.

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
