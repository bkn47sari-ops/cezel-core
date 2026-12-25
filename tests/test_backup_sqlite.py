import sqlite3

import pytest

from tools.backup_sqlite import backup_database


def test_backup_is_consistent_and_contains_database_data(tmp_path):
    source = tmp_path / "source.db"
    destination = tmp_path / "backups" / "copy.db"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
        db.execute("INSERT INTO sample VALUES ('cezel')")

    result = backup_database(source, destination)

    assert result == destination.resolve()
    assert destination.stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(destination) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("SELECT value FROM sample").fetchone()[0] == "cezel"


def test_backup_refuses_missing_source(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "missing.db", tmp_path / "backup.db")


def test_backup_refuses_overwriting_source(tmp_path):
    source = tmp_path / "source.db"
    with sqlite3.connect(source):
        pass
    with pytest.raises(ValueError):
        backup_database(source, source)


def test_backup_refuses_to_overwrite_existing_backup(tmp_path):
    source = tmp_path / "source.db"
    destination = tmp_path / "backup.db"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
        db.execute("INSERT INTO sample VALUES ('new')")
    destination.write_bytes(b"keep-existing-backup")

    with pytest.raises(FileExistsError):
        backup_database(source, destination)

    assert destination.read_bytes() == b"keep-existing-backup"
