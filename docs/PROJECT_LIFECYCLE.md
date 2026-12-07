# Project lifecycle and migration policy

Easy Property Management is a **brownfield project**. The repository already has
deployed workspaces, persisted records, backups, and released schema versions. Future
development must preserve data accepted by supported releases and provide an explicit
migration path whenever a persisted contract changes.

## Required migration path

For any change to a database schema, persisted record format, or data/API contract that
requires stored data to change, the owning design and implementation must specify:

- The source schema or format versions supported and the target version.
- A versioned, forward migration owned by the relevant store. Business workspace
  schema changes use Alembic revisions; other stores use their owning versioned
  resource mechanism.
- Migration ordering and deployment compatibility: use expand/migrate/contract when
  old and new application versions can overlap; otherwise document the controlled
  stop, upgrade, and start sequence.
- Transaction boundaries, interruption behavior, safe retry/idempotency, validation,
  and recovery if migration fails. Take and verify the required backup before an
  operational upgrade.
- Preservation of stable IDs, audit and domain history, file references, and
  relationships, plus validation from representative supported source versions.

Do not edit a released migration or baseline in place, silently reset or recreate a
deployed store, or discard records to avoid an upgrade. New stores initialize at the
latest schema; existing stores advance through the supported migration chain. If a
transformation cannot be automated safely, define operator-reviewed preflight,
backup, dry-run, recovery, and remediation steps before implementation.

Schema changes must update the executable schema, ORM/model and validators, migration
packaging, tests, and the schema master plus the owning store dictionary. The owning
design records the migration and rollout validation matrix. Read [database lifecycle
and validation](database/lifecycle-and-validation.md) for the schema-specific gates
and [hosting architecture](hosting/ARCHITECTURE.md) for hosted rollout constraints.

## Historical greenfield guidance

Older designs and archived records may describe a greenfield baseline, latest-format
only behavior, workspace rebuilding, or no migration compatibility. Those statements
record the assumptions at the time; they are not current implementation instructions.
Use this policy for new work and update any active design that still carries a
greenfield-only assumption before implementing it.
