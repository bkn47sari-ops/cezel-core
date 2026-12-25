"""Perform a safe, isolated SQLite restore drill without touching production data."""

import argparse
from contextlib import closing
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

from tools.verify_sqlite_backup import verify_database


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def restore_drill(
    source: Path, destination: Path, expected_sha256: str | None = None
) -> dict:
    """Restore source into a new destination and publish it only if it verifies.

    An optional SHA-256 checkpoint should be stored separately from the backup.
    The destination must not already exist. The source is opened read-only.
    A temporary file in the destination directory makes publication atomic.
    """
    source = source.expanduser()
    destination = destination.expanduser()
    if source.is_symlink():
        raise ValueError("SQLite backup source must not be a symbolic link")
    if destination.is_symlink():
        raise ValueError("Restore destination must not be a symbolic link")
    source = source.resolve()
    destination = destination.resolve()
    if source == destination:
        raise ValueError("Restore destination must differ from the source backup")
    if not source.is_file():
        raise FileNotFoundError(f"SQLite backup does not exist: {source}")
    if expected_sha256 is not None:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
            raise ValueError("Expected SHA-256 must contain exactly 64 hexadecimal characters")

    source_sha256 = sha256_file(source)
    checkpoint_verified = expected_sha256 is not None
    if checkpoint_verified and source_sha256.lower() != expected_sha256.lower():
        raise ValueError("Backup SHA-256 does not match the external checkpoint")

    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".restore.tmp",
        dir=destination.parent,
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin:
            with origin:
                with closing(sqlite3.connect(temporary)) as restored:
                    with restored:
                        origin.backup(restored)

        if sha256_file(source) != source_sha256:
            raise RuntimeError("Source backup changed during the restore drill")

        report = verify_database(temporary)
        if not report["healthy"]:
            raise RuntimeError("Restored SQLite copy failed integrity verification")

        restored_sha256 = sha256_file(temporary)
        os.chmod(temporary, 0o600)
        # Atomic, no-overwrite publication. Existing recovery data is never replaced.
        os.link(temporary, destination)
        temporary.unlink()
        return {
            "restored": True,
            "source": str(source),
            "destination": str(destination),
            "source_sha256": source_sha256,
            "restored_sha256": restored_sha256,
            "checkpoint_verified": checkpoint_verified,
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
    parser.add_argument(
        "--expected-sha256",
        help="Optional SHA-256 checkpoint obtained from a separate trusted location",
    )
    args = parser.parse_args()
    try:
        report = restore_drill(args.backup, args.destination, args.expected_sha256)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print(f"Restore drill failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
