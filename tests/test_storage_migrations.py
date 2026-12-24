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

    assert versions == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]
    assert storage.get_memory("AI-1", "migration-check")["content"] == saved["content"]


def test_migration_plan_has_unique_increasing_versions():
    plan = storage._migration_plan()
    assert list(plan) == sorted(plan)
    assert len(plan) == len(set(plan))
    assert 1 in plan



def test_consensus_evaluation_storage_is_idempotent_and_listable(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "consensus-test.db"))
    storage.initialize()
    result = {"status": "consensus", "decision": "approve", "verified": False}
    first, created = storage.save_consensus_evaluation(
        "evaluation-1", "release-42", ["ballot-a", "ballot-b"], result
    )
    second, created_again = storage.save_consensus_evaluation(
        "evaluation-1", "release-42", ["ballot-a", "ballot-b"], result
    )
    assert created is True
    assert created_again is False
    assert first["consensus"] == result
    assert second["evaluation_id"] == "evaluation-1"
    assert storage.list_consensus_evaluations("release-42")[0]["consensus"] == result
