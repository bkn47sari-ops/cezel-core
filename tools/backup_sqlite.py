"""Create a consistent SQLite backup using SQLite's online backup API."""

import argparse
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def backup_database(source: Path, destination: Path) -> Path:
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if source == destination:
        raise ValueError("Backup destination must differ from the database file")
    if not source.is_file():
        raise FileNotFoundError(f"SQLite database does not exist: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as origin:
            with sqlite3.connect(temporary) as target:
                origin.backup(target)
                result = target.execute("PRAGMA integrity_check").fetchone()
                if not result or result[0] != "ok":
                    raise RuntimeError("SQLite backup integrity check failed")
        os.chmod(temporary, 0o600)
        # Create the final name atomically without replacing an existing backup.
        # The temporary file is in the same directory, so the hard link is local.
        os.link(temporary, destination)
        temporary.unlink()
        return destination
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Backup file path")
    args = parser.parse_args()

    if os.getenv("CEZEL_DATABASE_URL", "").strip().startswith(("postgres://", "postgresql://")):
        parser.error("PostgreSQL backups must use the hosting provider's backup tooling")

    source = Path(os.getenv("CEZEL_DB_PATH", "cezel.db"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = args.output or Path("backups") / f"cezel-{stamp}.sqlite3"
    try:
        result = backup_database(source, destination)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    print(f"SQLite backup created: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
