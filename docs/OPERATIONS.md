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

The application uses an ordered migration plan and records applied versions in `schema_migrations`. Migration 1 creates the memories and evolution proposal tables. Migration 2 creates metadata-only audit events and a timestamp index. Initialization skips versions already recorded. Future structural changes must be added under a new, increasing version. Never edit a migration that may already have been applied; add a new version instead. The runner is intentionally small and does not yet provide distributed migration locking, so run schema upgrades as a single deployment step before scaling application instances.

## Recovery checklist

1. Stop application traffic or put the API into maintenance mode.
2. Confirm the target database and backup timestamp.
3. Restore into the intended database.
4. Start the API and check `/health`.
5. Verify memory isolation and evolution proposal reads.
6. Re-enable traffic only after verification.

A successful `/health` response checks application availability, not backup integrity or database recovery. Production restore drills are still required.


## Task queue lifecycle

Tasks are first saved as `planned_not_dispatched`. An administrator may explicitly move one to `queued_waiting_for_worker` using `POST /internal/tasks/{task_id}/queue`. This is only a durable queue state: there is currently no worker process, inference runtime, or automatic dispatch. The API explicitly reports that execution has not started.

An administrator may cancel a task while it is `planned_not_dispatched` or `queued_waiting_for_worker` using `POST /internal/tasks/{task_id}/cancel`. Invalid transitions return HTTP 409; unknown task IDs return HTTP 404. Queue and cancellation actions create metadata-only audit events. A future worker must claim tasks atomically and introduce explicit running/completed/failed states before any execution is represented.


## Worker leases

Migration 4 adds worker ownership, lease expiry, and attempt counters to tasks. A worker authenticates with the separate `CEZEL_WORKER_TOKEN` and calls `POST /internal/worker/claim` with a validated worker ID. The API attempts to lease the oldest queued task for 120 seconds. A second worker cannot claim the same unexpired task. An expired lease may be reclaimed, incrementing the attempt counter.

A successful claim changes status to `worker_claimed`, but it does not execute the task or call an AI model. The owning worker may extend its active lease through `POST /internal/worker/{task_id}/heartbeat`; the worker ID must match the current lease owner and expired leases cannot be renewed. Heartbeats create metadata-only audit events. A lease owner may mark a task `completed` with a JSON result or `failed` with an error message through the matching worker endpoint. Both operations require the same worker ID and an unexpired lease; they clear the lease and record a metadata-only audit event. Migration 5 stores task results, failure messages, and finish timestamps. These endpoints record worker-reported outcomes; they do not prove that model inference occurred. No background worker process is deployed yet. Configure a strong, unique worker token only in the runtime secret store; never commit it to Git.


## Cooperative task cancellation

An administrator can cancel planned or queued tasks immediately. For a task already leased to a worker, the API sets cancel_requested rather than forcibly changing its status. The worker sees this flag in its next heartbeat response and should stop safely, then acknowledge through POST /internal/worker/{task_id}/cancelled. Only the current lease owner can acknowledge, and only while its lease remains active. Migration 6 adds the cancellation flag. This is cooperative cancellation; a worker that is offline or ignores heartbeats cannot be forcibly interrupted by the API.


## Cooperative worker runner v1

A pluggable polling runner is available at `python -m worker.runner`. It loads `CEZEL_WORKER_EXECUTOR` in `module:function` format before it claims any task. The callable receives `(task, cancel_event)` and must return a JSON-serializable dictionary. It must periodically inspect `cancel_event.is_set()` and stop safely when cancellation or lease-heartbeat failure is signaled. The runner renews the lease every configured heartbeat interval (default 30 seconds; the API lease is 120 seconds), acknowledges cooperative cancellation, and reports completion or failure through the worker API.

Required runtime settings are `CEZEL_API_BASE_URL`, `CEZEL_WORKER_ID`, `CEZEL_WORKER_TOKEN`, and `CEZEL_WORKER_EXECUTOR`. Optional settings are `CEZEL_WORKER_POLL_SECONDS`, `CEZEL_WORKER_HEARTBEAT_SECONDS`, and `CEZEL_WORKER_ONCE`. The executor is intentionally not bundled: this runner is infrastructure, not an AI model. Do not point it at unreviewed code. Use a dedicated worker token and a trusted executor package. A lease heartbeat failure signals the executor to stop and the runner refuses to submit a result.
