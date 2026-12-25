"""Perform a safe, isolated SQLite restore drill without touching production data."""

import argparse
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from tools.verify_sqlite_backup import verify_database


def restore_drill(source: Path, destination: Path) -> dict:
    """Restore source into a new destination and publish it only if it verifies.

    The destination must not already exist. The source is opened read-only.
    A temporary file in the destination directory makes publication atomic and
    prevents partial restore files from appearing at the requested path.
    """
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if source == destination:
        raise ValueError("Restore destination must differ from the source backup")
    if not source.is_file():
        raise FileNotFoundError(f"SQLite backup does not exist: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".restore.tmp",
        dir=destination.parent,
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as origin:
            with sqlite3.connect(temporary) as restored:
                origin.backup(restored)

        report = verify_database(temporary)
        if not report["healthy"]:
            raise RuntimeError("Restored SQLite copy failed integrity verification")

        os.chmod(temporary, 0o600)
        # Atomic, no-overwrite publication. Existing recovery data is never replaced.
        os.link(temporary, destination)
        temporary.unlink()
        return {
            "restored": True,
            "source": str(source),
            "destination": str(destination),
            "verification": report,
            "production_database_modified": False,
        }
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="SQLite backup to restore")
    parser.add_argument(
        "destination", type=Path,
        help="New isolated restore path; it must not already exist",
    )
    args = parser.parse_args()
    try:
        report = restore_drill(args.backup, args.destination)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print(f"Restore drill failed: {exc}", file=sys.stderr)
        return 1
    import json
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
