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


def test_restored_database_passes_application_startup_and_readiness(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import storage
    from app.main import app

    source = tmp_path / "backup.sqlite3"
    destination = tmp_path / "isolated" / "restore.sqlite3"

    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(source))
    storage.initialize()
    storage.save_memory("AI-1", "restore-check", "isolated-application-read")

    report = restore_drill(source, destination)
    assert report["verification"]["healthy"] is True

    monkeypatch.setattr(storage, "DB_PATH", str(destination))
    monkeypatch.setenv("CEZEL_API_TOKEN", "restore-test-admin-token")
    monkeypatch.setenv("CEZEL_AI_1_TOKEN", "")
    monkeypatch.setenv("CEZEL_AI_2_TOKEN", "")
    monkeypatch.setenv("CEZEL_AI_3_TOKEN", "")

    with TestClient(app) as client:
        health = client.get("/health")
        readiness = client.get("/ready")
        memory = client.get(
            "/internal/memory/AI-1",
            headers={"Authorization": "Bearer restore-test-admin-token"},
        )

    assert health.status_code == 200
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "ready"
    assert memory.status_code == 200
    assert memory.json()["memories"][0]["content"] == "isolated-application-read"


def test_restore_drill_rejects_symlink_source(tmp_path):
    source = tmp_path / "backup.sqlite3"
    alias = tmp_path / "backup-link.sqlite3"
    make_database(source)
    alias.symlink_to(source)

    with pytest.raises(ValueError, match="symbolic link"):
        restore_drill(alias, tmp_path / "restore.sqlite3")


def test_restore_drill_rejects_symlink_destination(tmp_path):
    source = tmp_path / "backup.sqlite3"
    target = tmp_path / "target.sqlite3"
    alias = tmp_path / "restore-link.sqlite3"
    make_database(source)
    alias.symlink_to(target)

    with pytest.raises(ValueError, match="symbolic link"):
        restore_drill(source, alias)

    assert not target.exists()
