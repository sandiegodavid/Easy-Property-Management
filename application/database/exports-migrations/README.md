# Operator Exports SQLite Resources

Owning Alembic schema resources for per-Operator `exports.sqlite` (`DATA-004` Slice A2).
Initialized exclusively through `app.platform.hosted_schema.initialize_store(HostedStore.EXPORTS, ...)`.
Never included in business backups, R2 evidence, or portable recovery packages.
