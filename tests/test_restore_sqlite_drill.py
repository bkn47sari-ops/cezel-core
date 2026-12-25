import sqlite3

import pytest

from tools.restore_sqlite_drill import restore_drill


def make_database(path):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
        db.execute("INSERT INTO sample VALUES ('cezel-recovery-check')")


def test_restore_drill_creates_verified_isolated_copy_without_changing_source(tmp_path):
    source = tmp_path / "backup.sqlite3"
    destination = tmp_path / "isolated" / "restore.sqlite3"
    make_database(source)
    original = source.read_bytes()

    report = restore_drill(source, destination)

    assert report["restored"] is True
    assert report["production_database_modified"] is False
    assert report["verification"]["healthy"] is True
    assert destination.stat().st_mode & 0o777 == 0o600
    assert source.read_bytes() == original
    with sqlite3.connect(destination) as db:
        assert db.execute("SELECT value FROM sample").fetchone()[0] == "cezel-recovery-check"


def test_restore_drill_never_overwrites_existing_destination(tmp_path):
    source = tmp_path / "backup.sqlite3"
    destination = tmp_path / "restore.sqlite3"
    make_database(source)
    destination.write_bytes(b"preserve-existing-file")

    with pytest.raises(FileExistsError):
        restore_drill(source, destination)

    assert destination.read_bytes() == b"preserve-existing-file"


def test_restore_drill_rejects_same_source_and_destination(tmp_path):
    source = tmp_path / "backup.sqlite3"
    make_database(source)

    with pytest.raises(ValueError):
        restore_drill(source, source)


def test_restore_drill_rejects_missing_source(tmp_path):
    with pytest.raises(FileNotFoundError):
        restore_drill(tmp_path / "missing.sqlite3", tmp_path / "restore.sqlite3")


def test_restore_drill_does_not_publish_corrupt_backup(tmp_path):
    source = tmp_path / "corrupt.sqlite3"
    destination = tmp_path / "restore.sqlite3"
    source.write_bytes(b"not a sqlite database")

    with pytest.raises(sqlite3.DatabaseError):
        restore_drill(source, destination)

    assert not destination.exists()
    assert list(tmp_path.glob(".restore.sqlite3.*.restore.tmp")) == []


def test_restore_drill_verifies_external_sha256_checkpoint(tmp_path):
    import hashlib

    source = tmp_path / "backup.sqlite3"
    destination = tmp_path / "restore.sqlite3"
    make_database(source)
    expected = hashlib.sha256(source.read_bytes()).hexdigest()

    report = restore_drill(source, destination, expected)

    assert report["checkpoint_verified"] is True
    assert report["source_sha256"] == expected
    assert len(report["restored_sha256"]) == 64


def test_restore_drill_rejects_wrong_external_sha256_checkpoint(tmp_path):
    source = tmp_path / "backup.sqlite3"
    destination = tmp_path / "restore.sqlite3"
    make_database(source)

    with pytest.raises(ValueError, match="does not match"):
        restore_drill(source, destination, "0" * 64)

    assert not destination.exists()


def test_restore_drill_rejects_malformed_external_sha256_checkpoint(tmp_path):
    source = tmp_path / "backup.sqlite3"
    destination = tmp_path / "restore.sqlite3"
    make_database(source)

    with pytest.raises(ValueError, match="64 hexadecimal"):
        restore_drill(source, destination, "not-a-hash")

    assert not destination.exists()
