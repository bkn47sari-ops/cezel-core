# SQLite backup encryption and recovery

CEZEL creates and verifies SQLite backups, but it does not implement
encryption or remote storage. Use a maintained encryption tool such as
[age](https://age-encryption.org/) outside the application process. Do not
write custom cryptography or commit keys to this repository.

## Key handling

1. Install the official `age` command-line tool on the trusted backup host.
2. Create an age identity using the age documentation.
3. Store the private identity file in a secret manager or a separately
   protected offline location. Do not store it beside backups, in Git, in a
   container image, or in CI logs.
4. Store the public recipient string as `CEZEL_BACKUP_AGE_RECIPIENT`. The
   recipient is not secret, but changes to it should be reviewed.
5. Keep a tested recovery copy of the private identity under a separate
   access-control and disaster-recovery process. A lost private identity makes
   its encrypted backups unrecoverable.

## Create and encrypt a SQLite backup

Run on a trusted host with access to the SQLite database:

```bash
set -euo pipefail
umask 077
BACKUP_FILE="backups/cezel-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
python -m tools.backup_sqlite --output "$BACKUP_FILE"
: "${CEZEL_BACKUP_AGE_RECIPIENT:?Set the age public recipient}"
age --recipient "$CEZEL_BACKUP_AGE_RECIPIENT" \
  --output "$BACKUP_FILE.age" "$BACKUP_FILE"
```

Confirm that the encrypted output exists and has a nonzero size before
transferring it to a separate account, region, or backup provider. Restrict
access to both the backup location and its audit logs. Do not upload plaintext
backups to public storage. Avoid retaining plaintext longer than the approved
backup workflow requires; deleting a file is not a guarantee of secure
erasure on SSDs, snapshots, or managed storage.

## Test decryption and integrity

Perform recovery drills in an isolated directory and database environment:

```bash
umask 077
: "${CEZEL_BACKUP_AGE_IDENTITY_FILE:?Set the private identity file path}"
age --decrypt --identity "$CEZEL_BACKUP_AGE_IDENTITY_FILE" \
  --output /secure/restore-test/cezel-restored.sqlite3 \
  /secure/backup-location/cezel-backup.sqlite3.age
python -m tools.verify_sqlite_backup \
  /secure/restore-test/cezel-restored.sqlite3
```

A verifier exit code of zero confirms SQLite integrity, no reported foreign
key violations, and internally consistent migration-version metadata when
present. It does not prove that the application can use the data. Continue the
drill by starting a separate CEZEL instance against a copy of the restored
database, checking `/ready`, migration status, and representative
authenticated reads. Never point a restore drill at the only production
database.

## Operational rules

- Keep encryption identities separate from the encrypted backup store.
- Test both key recovery and application-level restoration periodically.
- Preserve at least one known-good recovery point until a newer backup has
  passed the full restore drill.
- Use a dedicated trusted host or managed backup service. Do not use a public
  GitHub Actions runner as a production backup host.
- PostgreSQL deployments should use the provider's native backup and
  point-in-time recovery features; this guide covers SQLite backup files.
