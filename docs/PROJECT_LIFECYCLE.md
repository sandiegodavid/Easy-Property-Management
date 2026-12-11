# Project lifecycle

Easy Property Management remains a **greenfield project** until the AI triage feature
is delivered. There are no pilot users or customer workspaces to migrate.

## Current development scope

During this greenfield phase, develop against the current schema and format. Do not
add migration or legacy compatibility work. New workspaces use the latest schema.

After AI triage is delivered and before admitting pilot users, reassess project status
and define migration requirements if existing deployed data will need to be preserved.

Database changes still update the executable schema, models, validators, and schema
dictionaries together. See [database lifecycle and validation](database/lifecycle-and-validation.md).
