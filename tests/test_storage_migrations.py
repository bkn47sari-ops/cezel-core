from app import storage
import pytest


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

    assert versions == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21]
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


def test_decision_reviews_are_append_only_and_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "decision-review.db"))
    storage.initialize()
    storage.save_consensus_evaluation(
        "eval-1", "decision-1", ["b1", "b2"],
        {"status": "consensus", "decision": "approve", "verified": False},
    )
    first = storage.create_decision_review(
        "review-1", "eval-1", "mixed", "Some targets were met.", "admin"
    )
    second = storage.create_decision_review(
        "review-2", "eval-1", "successful", "Follow-up completed.", "admin"
    )
    assert first["outcome"] == "mixed"
    assert [r["review_id"] for r in storage.list_decision_reviews("eval-1")] == [
        "review-1", "review-2"
    ]
    assert storage.list_decision_reviews("missing") == []


def test_knowledge_graph_storage_is_idempotent_and_traversable(tmp_path, monkeypatch):
    monkeypatch.setattr(storage,"DATABASE_URL","")
    monkeypatch.setattr(storage,"DB_PATH",str(tmp_path/"knowledge-graph.db"))
    storage.initialize()
    one=storage.create_knowledge_node("n1","decision","Decision","d-1",{})
    two=storage.create_knowledge_node("n2","evidence","Evidence","e-1",{})
    assert one["node_id"]=="n1" and two["node_id"]=="n2"
    assert storage.create_knowledge_node("n3","decision","Duplicate","d-1",{}) is None
    assert storage.create_knowledge_edge("edge1","n1","n2","references",{})["edge_id"]=="edge1"
    assert storage.create_knowledge_edge("edge2","n1","n2","references",{}) is None
    assert storage.get_knowledge_neighborhood("n1")["outgoing"][0]["node"]["node_id"]=="n2"
    assert storage.get_knowledge_neighborhood("missing") is None

def test_concurrent_processes_initialize_schema_once(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys

    database_path = tmp_path / "concurrent-migrations.db"
    env = os.environ.copy()
    env["CEZEL_DATABASE_URL"] = ""
    env["CEZEL_DB_PATH"] = str(database_path)
    command = [
        sys.executable,
        "-c",
        "from app.storage import initialize; initialize()",
    ]

    processes = [
        subprocess.Popen(command, env=env, cwd=os.getcwd())
        for _ in range(4)
    ]
    return_codes = [process.wait(timeout=30) for process in processes]
    assert return_codes == [0, 0, 0, 0]

    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(database_path))
    with storage.connect() as db:
        versions = [
            row["version"]
            for row in storage._execute(
                db, "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]
        tables = {
            row["name"]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }

    assert versions == list(range(1, 22))
    assert "evaluation_runs" in tables
    assert "knowledge_review_syntheses" in tables

def test_failed_migration_rolls_back_schema_and_can_retry(tmp_path, monkeypatch):
    database_path = tmp_path / "failed-migration.db"
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(database_path))
    real_plan = storage._migration_plan
    monkeypatch.setattr(
        storage,
        "_migration_plan",
        lambda: {
            1: ("CREATE TABLE migration_probe (id INTEGER PRIMARY KEY)",),
            2: ("THIS IS NOT VALID SQL",),
        },
    )

    import pytest

    with pytest.raises(Exception):
        storage.initialize()

    with storage.connect() as db:
        tables = {
            row["name"]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert "migration_probe" not in tables
    assert "schema_migrations" not in tables

    monkeypatch.setattr(storage, "_migration_plan", real_plan)
    storage.initialize()
    with storage.connect() as db:
        versions = [
            row["version"]
            for row in storage._execute(
                db, "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]
    assert versions == list(range(1, 22))

def test_postgres_failed_migration_rolls_back_schema_and_can_retry(monkeypatch):
    import os
    import uuid
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    import psycopg
    import pytest

    database_url = os.getenv("CEZEL_DATABASE_URL", "").strip()
    if not database_url.startswith(("postgres://", "postgresql://")):
        pytest.skip("PostgreSQL integration database is not configured")

    schema = f"migration_rollback_{uuid.uuid4().hex}"
    with psycopg.connect(database_url) as admin:
        admin.execute(f'CREATE SCHEMA "{schema}"')

    parts = urlsplit(database_url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["options"] = f"-csearch_path={schema}"
    isolated_url = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )
    real_plan = storage._migration_plan
    monkeypatch.setattr(storage, "DATABASE_URL", isolated_url)
    monkeypatch.setattr(
        storage,
        "_migration_plan",
        lambda: {
            1: ("CREATE TABLE migration_probe (id INTEGER PRIMARY KEY)",),
            2: ("THIS IS NOT VALID SQL",),
        },
    )

    try:
        with pytest.raises(Exception):
            storage.initialize()

        with storage.connect() as db:
            state = storage._execute(
                db,
                "SELECT to_regclass('migration_probe') AS probe, "
                "to_regclass('schema_migrations') AS migrations",
            ).fetchone()
        assert state["probe"] is None
        assert state["migrations"] is None

        monkeypatch.setattr(storage, "_migration_plan", real_plan)
        storage.initialize()
        with storage.connect() as db:
            versions = [
                row["version"]
                for row in storage._execute(
                    db, "SELECT version FROM schema_migrations ORDER BY version"
                ).fetchall()
            ]
        assert versions == list(range(1, 22))
    finally:
        with psycopg.connect(database_url) as admin:
            admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')

def test_migration_status_detects_missing_and_unexpected_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "migration-status.db"))
    storage.initialize()

    healthy = storage.migration_status()
    assert healthy["healthy"] is True
    assert healthy["history_available"] is True
    assert healthy["current_version"] == 21
    assert healthy["missing_versions"] == []
    assert healthy["unexpected_versions"] == []

    with storage.connect() as db:
        storage._execute(db, "DELETE FROM schema_migrations WHERE version = ?", (21,))
        storage._execute(db, "INSERT INTO schema_migrations (version) VALUES (?)", (999,))

    damaged = storage.migration_status()
    assert damaged["healthy"] is False
    assert damaged["missing_versions"] == [21]
    assert damaged["unexpected_versions"] == [999]
    assert damaged["current_version"] == 999




def test_database_integrity_check_reports_sqlite_health_and_foreign_key_damage(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "integrity-check.db"))
    storage.initialize()

    healthy = storage.database_integrity_check()
    assert healthy["healthy"] is True
    assert healthy["engine"] == "sqlite"
    assert healthy["quick_check"] == ["ok"]
    assert healthy["foreign_key_violations"] == []

    with storage.connect() as db:
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute(
            """INSERT INTO knowledge_edges
               (edge_id, source_node_id, target_node_id, relation_type, metadata_json)
               VALUES ('orphan-edge', 'missing-source', 'missing-target', 'references', '{}')"""
        )

    damaged = storage.database_integrity_check()
    assert damaged["healthy"] is False
    assert len(damaged["foreign_key_violations"]) == 2
    assert all(item["table"] == "knowledge_edges" for item in damaged["foreign_key_violations"])


def test_sqlite_connections_enforce_foreign_keys(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setattr(storage, "DATABASE_URL", "")
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "foreign-keys.db"))
    storage.initialize()

    with storage.connect() as db:
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                """INSERT INTO knowledge_edges
                   (edge_id, source_node_id, target_node_id, relation_type, metadata_json)
                   VALUES ('orphan-edge', 'missing-source', 'missing-target', 'references', '{}')"""
            )
