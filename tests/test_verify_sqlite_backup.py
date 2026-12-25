import sqlite3

from tools.verify_sqlite_backup import verify_database


def test_verifier_accepts_healthy_database_and_is_read_only(tmp_path):
    database = tmp_path / "healthy.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        db.execute(
            "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))"
        )
        db.execute("INSERT INTO parent VALUES (1)")
        db.execute("INSERT INTO child VALUES (1)")
        db.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)"
        )
        db.executemany(
            "INSERT INTO schema_migrations(version) VALUES (?)",
            [(1,), (2,), (3,)],
        )

    before = database.read_bytes()
    report = verify_database(database)

    assert report["healthy"] is True
    assert report["integrity_check"] == ["ok"]
    assert report["foreign_key_violations"] == []
    assert report["migration_versions"] == [1, 2, 3]
    assert report["read_only"] is True
    assert database.read_bytes() == before


def test_verifier_reports_foreign_key_violations(tmp_path):
    database = tmp_path / "foreign-keys.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        db.execute(
            "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))"
        )
        db.execute("INSERT INTO child VALUES (99)")

    report = verify_database(database)

    assert report["healthy"] is False
    assert len(report["foreign_key_violations"]) == 1


def test_verifier_rejects_duplicate_migration_versions(tmp_path):
    database = tmp_path / "migrations.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE schema_migrations (version INTEGER)")
        db.executemany(
            "INSERT INTO schema_migrations(version) VALUES (?)",
            [(1,), (1,)],
        )

    report = verify_database(database)

    assert report["healthy"] is False
    assert report["migration_history_valid"] is False


def test_verifier_rejects_missing_file(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        verify_database(tmp_path / "missing.sqlite3")



def test_verifier_rejects_missing_migration_version(tmp_path):
    database = tmp_path / "migration-gap.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)")
        db.executemany(
            "INSERT INTO schema_migrations(version) VALUES (?)",
            [(1,), (3,)],
        )

    report = verify_database(database)

    assert report["healthy"] is False
    assert report["migration_history_valid"] is False
