"""Read-only integrity verification for a SQLite database or backup."""

import argparse
from contextlib import closing
import json
import sqlite3
import sys
from pathlib import Path


def verify_database(path: Path) -> dict:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"SQLite file does not exist: {path}")

    uri = path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        integrity_rows = [row[0] for row in db.execute("PRAGMA integrity_check")]
        foreign_key_violations = [
            {
                "table": row[0],
                "rowid": row[1],
                "parent": row[2],
                "fkid": row[3],
            }
            for row in db.execute("PRAGMA foreign_key_check")
        ]
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        migration_versions = None
        if "schema_migrations" in tables:
            migration_versions = [
                row[0]
                for row in db.execute(
                    "SELECT version FROM schema_migrations ORDER BY version"
                )
            ]

    migration_history_valid = (
        migration_versions is None
        or (
            bool(migration_versions)
            and all(isinstance(version, int) for version in migration_versions)
            and migration_versions == list(range(1, len(migration_versions) + 1))
        )
    )
    healthy = (
        integrity_rows == ["ok"]
        and not foreign_key_violations
        and migration_history_valid
    )
    return {
        "path": str(path),
        "healthy": healthy,
        "integrity_check": integrity_rows,
        "foreign_key_violations": foreign_key_violations,
        "migration_versions": migration_versions,
        "migration_history_valid": migration_history_valid,
        "read_only": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="SQLite database or backup file")
    args = parser.parse_args()
    try:
        report = verify_database(args.database)
    except (OSError, sqlite3.Error) as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["healthy"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
