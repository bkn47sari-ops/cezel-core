from tools.retention_sqlite_backups import select_backups


def _backup(directory, stamp):
    path = directory / f"cezel-{stamp}.sqlite3"
    path.write_bytes(b"backup")
    return path


def test_retention_keeps_latest_daily_weekly_and_monthly_points(tmp_path):
    newest = _backup(tmp_path, "20261225T120000Z")
    same_day_older = _backup(tmp_path, "20261225T080000Z")
    prior_week = _backup(tmp_path, "20261217T120000Z")
    prior_month = _backup(tmp_path, "20261120T120000Z")
    expired = _backup(tmp_path, "20251020T120000Z")
    (tmp_path / "not-a-cezel-backup.sqlite3").write_bytes(b"keep")

    expired_paths = select_backups(
        tmp_path, keep_daily=1, keep_weekly=2, keep_monthly=2
    )

    assert newest not in expired_paths
    assert prior_week not in expired_paths
    assert prior_month not in expired_paths
    assert same_day_older in expired_paths
    assert expired in expired_paths


def test_retention_rejects_negative_counts(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        select_backups(tmp_path, keep_daily=-1, keep_weekly=4, keep_monthly=12)


def test_retention_ignores_invalid_timestamp_names(tmp_path):
    invalid = tmp_path / "cezel-20261340T250000Z.sqlite3"
    invalid.write_bytes(b"keep")

    assert select_backups(tmp_path, 0, 0, 0) == []
