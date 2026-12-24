# CEZEL Operations: database backups and recovery

## Database configuration

- PostgreSQL: set `CEZEL_DATABASE_URL` to the private connection URL supplied by the database provider.
- SQLite development: leave `CEZEL_DATABASE_URL` empty and set `CEZEL_DB_PATH` to a persistent local path.
- Never commit connection URLs, passwords, or API tokens.

## PostgreSQL backup

Run this from a trusted machine with PostgreSQL client tools installed. Keep the output in encrypted storage:

```bash
pg_dump --format=custom --no-owner --file=cezel-backup.dump "$CEZEL_DATABASE_URL"
```

## PostgreSQL restore

Restore into a newly created or deliberately selected database. This command replaces objects in the target database, so verify the target before running it:

```bash
pg_restore --clean --if-exists --no-owner --dbname="$CEZEL_DATABASE_URL" cezel-backup.dump
```

## SQLite backup

Stop application writes first, then copy the database file and keep the copy outside the repository. For a consistent online backup, use Python's sqlite3 backup API rather than copying a live database file.

## Schema version

The application records the initial schema marker in `schema_migrations` (version 1). Future structural changes must be added as ordered, reviewed migrations. Do not edit an already-applied migration; add a new version instead.

## Recovery checklist

1. Stop application traffic or put the API into maintenance mode.
2. Confirm the target database and backup timestamp.
3. Restore into the intended database.
4. Start the API and check `/health`.
5. Verify memory isolation and evolution proposal reads.
6. Re-enable traffic only after verification.

A successful `/health` response checks application availability, not backup integrity or database recovery. Production restore drills are still required.
