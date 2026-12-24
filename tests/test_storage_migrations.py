from app import storage


def test_migrations_are_recorded_and_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "migration-test.db"))

    storage.initialize()
    saved = storage.save_memory("AI-1", "migration-check", "keep this data")

    storage.initialize()
    with storage.connect() as db:
        versions = [
            row["version"]
            for row in storage._execute(
                db, "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]

    assert versions == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]
    assert storage.get_memory("AI-1", "migration-check")["content"] == saved["content"]


def test_migration_plan_has_unique_increasing_versions():
    plan = storage._migration_plan()
    assert list(plan) == sorted(plan)
    assert len(plan) == len(set(plan))
    assert 1 in plan
