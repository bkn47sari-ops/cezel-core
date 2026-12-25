# CEZEL Core deployment guide

This repository includes a container image definition for a production-style
API process. A deployment platform, database, domain, TLS termination, and
runtime secrets must still be configured by the operator.

## Container

Build and run locally:

```bash
docker build -t cezel-core .
docker run --rm -p 8000:8000 \
  -e CEZEL_API_TOKEN="$CEZEL_API_TOKEN" \
  -e CEZEL_AI_1_TOKEN="$CEZEL_AI_1_TOKEN" \
  -e CEZEL_AI_2_TOKEN="$CEZEL_AI_2_TOKEN" \
  -e CEZEL_AI_3_TOKEN="$CEZEL_AI_3_TOKEN" \
  -e CEZEL_WORKER_TOKEN="$CEZEL_WORKER_TOKEN" \
  -e CEZEL_DATABASE_URL="$CEZEL_DATABASE_URL" \
  cezel-core
```

The image runs as an unprivileged user, exposes port 8000 by default, and
provides a container health check against `/health`. The platform's `PORT`
environment variable is honored.

## Required production configuration

- Set a strong, unique `CEZEL_API_TOKEN`.
- Set separate, strong `CEZEL_AI_1_TOKEN`, `CEZEL_AI_2_TOKEN`,
  `CEZEL_AI_3_TOKEN`, and `CEZEL_WORKER_TOKEN` values.
- Set `CEZEL_DATABASE_URL` to a managed PostgreSQL connection string.
- Store all credentials in the platform's secret manager, never in Git,
  image layers, build arguments, or public logs.
- Attach persistent storage only if deliberately using SQLite. The default
  container data path is `/data/cezel.db`.
- Terminate public HTTPS at a trusted platform ingress or reverse proxy.
  Do not expose an unencrypted production API to the public internet.

## SQLite backup

For a local or deliberately SQLite-backed deployment, run:

```bash
python -m tools.backup_sqlite --output backups/cezel-backup.sqlite3
```

The source path follows `CEZEL_DB_PATH` (default `cezel.db`). The utility uses SQLite's online backup API, validates the resulting database, and writes the backup with owner-only file permissions. It refuses to overwrite an existing backup path, so a naming collision cannot silently destroy an earlier copy. Store backup files outside the application container and encrypt them at rest. Verify a backup at any time with the read-only checker: `python -m tools.verify_sqlite_backup backups/cezel-YYYYmmddTHHMMSSZ.sqlite3`. It reports SQLite integrity, foreign-key violations, and migration-version metadata when present; exit code 0 means the checks passed. Run this before a restore drill, then still verify application-level behavior after restoring. For a safe local SQLite restore drill, run `python -m tools.restore_sqlite_drill backups/cezel-YYYYmmddTHHMMSSZ.sqlite3 restore-drills/cezel-restore.sqlite3`. The destination must be new and must not already exist. The tool opens the source read-only, restores into a temporary file beside the destination, runs the read-only integrity/foreign-key/migration checks, and publishes the copy atomically only when healthy. It never writes to the source or production database, refuses to overwrite an existing destination, and uses owner-only permissions. To compare the backup against a SHA-256 checkpoint saved in a separate trusted location, add `--expected-sha256 [64-hex-digest]`; a mismatch aborts before restore, and the report includes source and restored-copy hashes. Without an external checkpoint, the tool reports that checkpoint verification was not performed. A hash stored only beside the backup is not an independent trust anchor. Then start a separate test instance pointed at that isolated copy and verify `/ready` plus representative authenticated reads. Never point a restore drill at the production database. This utility does not back up PostgreSQL. For a PostgreSQL deployment, prefer the managed provider's automated backups and point-in-time recovery. For an additional portable logical backup, use a trusted machine with a compatible PostgreSQL client:

```bash
umask 077
: "${CEZEL_DATABASE_URL:?Set the PostgreSQL connection URL securely}"
BACKUP_FILE="cezel-postgres-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --format=custom --no-owner --no-acl \
  --file="$BACKUP_FILE" "$CEZEL_DATABASE_URL"
pg_restore --list "$BACKUP_FILE" >/dev/null
```

Keep the dump outside the application container, encrypt it at rest, restrict access, and copy it to a separate backup location. Do not place the connection URL in shell history, source control, command-line literals, or logs. Use a secret manager or a protected environment variable.

For a restore drill, provision a separate, empty PostgreSQL database and set its connection URL as `CEZEL_RESTORE_DATABASE_URL`. Then restore into that isolated database:

```bash
: "${CEZEL_RESTORE_DATABASE_URL:?Set an isolated restore database URL}"
pg_restore --no-owner --no-acl \
  --dbname="$CEZEL_RESTORE_DATABASE_URL" "$BACKUP_FILE"
```

Start a test instance pointed at the restored database, verify `/ready`, and perform representative authenticated reads. Confirm expected schema migration versions and application behavior before accepting the backup. Never restore over the only production database during a drill. A successful `pg_restore` alone is not proof that the application can use the restored data.

## Backup retention and recovery security

Backups are not configured or uploaded automatically by this repository. Configure the database provider's scheduled backups and point-in-time recovery separately. A practical starting retention policy is 7 daily, 4 weekly, and 12 monthly recovery points, adjusted to the service's recovery objectives and storage limits. Keep at least one encrypted copy in a separate account or region, restrict restore permissions, and periodically test a restore into an isolated database. Treat backup encryption keys as production secrets and test key recovery as part of the drill. Never delete the last known-good backup until a newer backup has passed integrity and application-level restore checks.

For SQLite, schedule `python -m tools.backup_sqlite` with the host's scheduler and send the resulting files to encrypted off-host storage. See [backup encryption and recovery](BACKUP_SECURITY.md) for an age-based encryption and restore-drill procedure. The utility creates a local backup only; it does not implement scheduling, remote upload, retention deletion, or encryption. A separate retention planner can identify old timestamped backups without deleting anything by default:

```bash
python -m tools.retention_sqlite_backups --directory backups
```

Review the proposed deletions, then pass `--apply` only when the directory contains verified backups and the retention policy is approved. The planner considers only files matching `cezel-YYYYmmddTHHMMSSZ.sqlite3`; it ignores other files and symlinks. Defaults retain the newest backup for 7 daily dates, 4 ISO weeks, and 12 calendar months. This is a local cleanup tool, not an automated scheduler. Do not use a public GitHub Actions runner as a production backup host.

## Release procedure

1. Build the image from a reviewed commit on `main`.
2. Run the full CI suite and require a successful result before release.
3. Provision PostgreSQL and configure runtime secrets.
4. Deploy the API and allow its migration runner to initialize the schema.
   PostgreSQL migrations are serialized with a transaction-scoped advisory
   lock; SQLite uses an immediate write transaction. Still prefer a controlled
   first deployment and verify migration status before adding replicas.
5. Verify `GET /health` and `GET /ready` in the deployment environment.
   Both endpoints are currently public; `/health` is liveness and `/ready`
   checks database connectivity. Do not expose database details in either response.
6. Verify the admin console at `/admin` using the administrator token.
7. Configure and test an inference provider explicitly if model responses are
   required. Without a configured inference backend, `/internal/chat` remains
   unavailable by design.
8. Configure backups and perform a restore drill before relying on production
   data.

## Current boundaries

A successful container build does not mean CEZEL has been deployed. This
repository does not include a hosting account, domain, production database,
provider credentials, or a configured model. AI-1, AI-2, and AI-3 remain
workflow roles until inference backends are explicitly configured. Scale API replicas only after validating shared dependencies, deployment
coordination, and operational monitoring.
