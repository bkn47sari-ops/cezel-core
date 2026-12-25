"""Plan or apply retention for timestamped CEZEL SQLite backups.

Only files named cezel-YYYYmmddTHHMMSSZ.sqlite3 are considered.
The default mode is a dry run; pass --apply to delete expired files.
"""

import argparse
import re
from datetime import datetime
from pathlib import Path

BACKUP_NAME = re.compile(r"^cezel-(\d{8}T\d{6}Z)\.sqlite3$")


def select_backups(directory: Path, keep_daily: int, keep_weekly: int, keep_monthly: int):
    if min(keep_daily, keep_weekly, keep_monthly) < 0:
        raise ValueError("Retention counts cannot be negative")

    backups = []
    for path in directory.iterdir():
        if path.is_symlink() or not path.is_file():
            continue
        match = BACKUP_NAME.fullmatch(path.name)
        if not match:
            continue
        try:
            timestamp = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ")
        except ValueError:
            continue
        backups.append((timestamp, path))

    backups.sort(reverse=True)
    keep = set()
    daily_dates = []
    weekly_periods = []
    monthly_periods = []

    for timestamp, path in backups:
        if timestamp.date() not in daily_dates and len(daily_dates) < keep_daily:
            daily_dates.append(timestamp.date())
            keep.add(path)
        iso = timestamp.isocalendar()
        week = (iso.year, iso.week)
        if week not in weekly_periods and len(weekly_periods) < keep_weekly:
            weekly_periods.append(week)
            keep.add(path)
        month = (timestamp.year, timestamp.month)
        if month not in monthly_periods and len(monthly_periods) < keep_monthly:
            monthly_periods.append(month)
            keep.add(path)

    return [path for _, path in backups if path not in keep]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("backups"))
    parser.add_argument("--keep-daily", type=int, default=7)
    parser.add_argument("--keep-weekly", type=int, default=4)
    parser.add_argument("--keep-monthly", type=int, default=12)
    parser.add_argument("--apply", action="store_true", help="Delete expired backups; default is dry-run")
    args = parser.parse_args()

    try:
        expired = select_backups(args.directory, args.keep_daily, args.keep_weekly, args.keep_monthly)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if not expired:
        print("No expired CEZEL SQLite backups found.")
        return 0

    for path in expired:
        if args.apply:
            path.unlink()
            print(f"Deleted: {path}")
        else:
            print(f"Would delete: {path}")
    if not args.apply:
        print("Dry run only. Pass --apply to delete these files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
