import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

DATABASE_URL = os.getenv("CEZEL_DATABASE_URL", "").strip()
DB_PATH = os.getenv("CEZEL_DB_PATH", "cezel.db")


def _uses_postgres() -> bool:
    return DATABASE_URL.startswith(("postgres://", "postgresql://"))


@contextmanager
def connect() -> Iterator[Any]:
    if _uses_postgres():
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("PostgreSQL support requires psycopg") from exc
        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as db:
            yield db
    else:
        path = Path(DB_PATH)
        if str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(DB_PATH) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db


def _execute(db: Any, sql: str, params: tuple = ()) -> Any:
    if _uses_postgres():
        sql = sql.replace("?", "%s")
    return db.execute(sql, params)


def _row_dict(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def _migration_plan() -> dict[int, tuple[str, ...]]:
    id_type = "BIGSERIAL PRIMARY KEY" if _uses_postgres() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    return {
        1: (
            f"""CREATE TABLE IF NOT EXISTS memories (
                id {id_type},
                core TEXT NOT NULL,
                memory_key TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(core, memory_key)
            )""",
            f"""CREATE TABLE IF NOT EXISTS evolution_proposals (
                id {id_type},
                core TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TEXT
            )""",
        ),
        2: (
            f"""CREATE TABLE IF NOT EXISTS audit_events (
                id {id_type},
                event_type TEXT NOT NULL,
                actor_scope TEXT NOT NULL,
                core TEXT,
                resource_key TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_audit_events_created_at ON audit_events(created_at)",
        ),
        3: (
            """CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                task_type TEXT NOT NULL,
                assigned_core TEXT NOT NULL,
                objective TEXT NOT NULL,
                constraints_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at)",
            "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)",
        ),
        4: (
            "ALTER TABLE tasks ADD COLUMN worker_id TEXT",
            "ALTER TABLE tasks ADD COLUMN lease_expires_at TEXT",
            "ALTER TABLE tasks ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0",
            "CREATE INDEX IF NOT EXISTS idx_tasks_lease ON tasks(status, lease_expires_at)",
        ),
        5: (
            "ALTER TABLE tasks ADD COLUMN result_json TEXT",
            "ALTER TABLE tasks ADD COLUMN error_message TEXT",
            "ALTER TABLE tasks ADD COLUMN finished_at TEXT",
        ),
        6: (
            "ALTER TABLE tasks ADD COLUMN cancel_requested BOOLEAN NOT NULL DEFAULT FALSE",
        ),
        7: (
            """CREATE TABLE IF NOT EXISTS task_dependencies (
                task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                depends_on_task_id TEXT NOT NULL REFERENCES tasks(task_id),
                PRIMARY KEY (task_id, depends_on_task_id),
                CHECK (task_id != depends_on_task_id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_task_dependencies_parent ON task_dependencies(depends_on_task_id)",
        ),
        8: (
            """CREATE TABLE IF NOT EXISTS core_messages (
                message_id TEXT PRIMARY KEY,
                sender_core TEXT NOT NULL,
                recipient_core TEXT NOT NULL,
                task_id TEXT,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                acknowledged_at TEXT,
                CHECK (sender_core != recipient_core),
                CHECK (status IN ('pending', 'acknowledged'))
            )""",
            "CREATE INDEX IF NOT EXISTS idx_core_messages_inbox ON core_messages(recipient_core, status, created_at)",
        ),
        9: (
            """CREATE TABLE IF NOT EXISTS improvement_observations (
                core TEXT NOT NULL,
                pattern_key TEXT NOT NULL,
                occurrence_count INTEGER NOT NULL DEFAULT 0,
                first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (core, pattern_key)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_improvement_observations_core ON improvement_observations(core, occurrence_count)",
        ),
        10: (
            """CREATE TABLE IF NOT EXISTS research_evidence (
                evidence_id TEXT PRIMARY KEY,
                canonical_url TEXT NOT NULL,
                title TEXT,
                publisher TEXT,
                published_at TEXT,
                content_sha256 TEXT NOT NULL,
                extracted_text TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(canonical_url, content_sha256)
            )""",
            f"""CREATE TABLE IF NOT EXISTS research_claims (
                id {id_type},
                evidence_id TEXT NOT NULL REFERENCES research_evidence(evidence_id) ON DELETE CASCADE,
                claim_key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(evidence_id, claim_key)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_research_evidence_url ON research_evidence(canonical_url)",
            "CREATE INDEX IF NOT EXISTS idx_research_claims_key ON research_claims(claim_key)",
        ),

        11: (
            "ALTER TABLE research_claims ADD COLUMN evidence_excerpt TEXT",
            "ALTER TABLE research_claims ADD COLUMN support_status TEXT NOT NULL DEFAULT 'unassessed'",
        ),
        12: (
            """CREATE TABLE IF NOT EXISTS research_reviews (
                message_id TEXT PRIMARY KEY REFERENCES core_messages(message_id) ON DELETE CASCADE,
                claim_key TEXT NOT NULL,
                reviewer_core TEXT NOT NULL CHECK (reviewer_core = 'AI-1'),
                review_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_research_reviews_claim ON research_reviews(claim_key, created_at)",
        ),
        13: (
            "ALTER TABLE research_reviews ADD COLUMN returned_message_id TEXT REFERENCES core_messages(message_id)",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_research_reviews_returned_message ON research_reviews(returned_message_id) WHERE returned_message_id IS NOT NULL",
        ),
        14: (
            """CREATE TABLE IF NOT EXISTS consensus_evaluations (
                evaluation_id TEXT PRIMARY KEY,
                decision_id TEXT NOT NULL,
                ballot_message_ids_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_consensus_evaluations_decision ON consensus_evaluations(decision_id, created_at)",
        ),
        15: (
            """CREATE TABLE IF NOT EXISTS decision_reviews (
                review_id TEXT PRIMARY KEY,
                evaluation_id TEXT NOT NULL REFERENCES consensus_evaluations(evaluation_id) ON DELETE CASCADE,
                outcome TEXT NOT NULL CHECK (outcome IN ('successful', 'unsuccessful', 'mixed', 'unknown')),
                summary TEXT NOT NULL,
                reviewer_scope TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_decision_reviews_evaluation ON decision_reviews(evaluation_id, created_at)",
        ),
        16: (
            """CREATE TABLE IF NOT EXISTS knowledge_nodes (
                node_id TEXT PRIMARY KEY,
                node_type TEXT NOT NULL CHECK (node_type IN ('core', 'decision', 'research_claim', 'evidence', 'task', 'consensus_evaluation')),
                label TEXT NOT NULL,
                external_ref TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(node_type, external_ref)
            )""",
            """CREATE TABLE IF NOT EXISTS knowledge_edges (
                edge_id TEXT PRIMARY KEY,
                source_node_id TEXT NOT NULL REFERENCES knowledge_nodes(node_id) ON DELETE CASCADE,
                target_node_id TEXT NOT NULL REFERENCES knowledge_nodes(node_id) ON DELETE CASCADE,
                relation_type TEXT NOT NULL CHECK (relation_type IN ('supports', 'contradicts', 'reviewed_by', 'produced', 'depends_on', 'participates_in', 'references')),
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source_node_id, target_node_id, relation_type),
                CHECK (source_node_id != target_node_id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_knowledge_edges_source ON knowledge_edges(source_node_id)",
            "CREATE INDEX IF NOT EXISTS idx_knowledge_edges_target ON knowledge_edges(target_node_id)",
        ),
        17: (
            """CREATE TABLE IF NOT EXISTS knowledge_review_requests (
                request_id TEXT PRIMARY KEY,
                node_id TEXT NOT NULL REFERENCES knowledge_nodes(node_id) ON DELETE CASCADE,
                assigned_core TEXT NOT NULL CHECK (assigned_core IN ('AI-1', 'AI-2', 'AI-3')),
                review_role TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'acknowledged')),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                acknowledged_at TEXT,
                UNIQUE(node_id, assigned_core)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_knowledge_review_inbox ON knowledge_review_requests(assigned_core, status, created_at)",
        ),
        18: (
            """CREATE TABLE IF NOT EXISTS knowledge_review_results (
                request_id TEXT PRIMARY KEY REFERENCES knowledge_review_requests(request_id) ON DELETE CASCADE,
                assigned_core TEXT NOT NULL CHECK (assigned_core IN ('AI-1', 'AI-2', 'AI-3')),
                result_json TEXT NOT NULL,
                submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_knowledge_review_results_core ON knowledge_review_results(assigned_core, submitted_at)",
        ),
        19: (
            """CREATE TABLE IF NOT EXISTS knowledge_review_syntheses (
                snapshot_id TEXT PRIMARY KEY,
                node_id TEXT NOT NULL REFERENCES knowledge_nodes(node_id) ON DELETE CASCADE,
                source_fingerprint TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(node_id, source_fingerprint)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_knowledge_review_syntheses_node ON knowledge_review_syntheses(node_id, created_at)",
        ),
        20: (
            "ALTER TABLE knowledge_review_syntheses ADD COLUMN result_fingerprint TEXT",
            "ALTER TABLE knowledge_review_syntheses ADD COLUMN integrity_version INTEGER NOT NULL DEFAULT 0",
        ),
        21: (
            """CREATE TABLE IF NOT EXISTS evaluation_runs (
                evaluation_id TEXT PRIMARY KEY,
                core TEXT NOT NULL CHECK (core IN ('AI-1', 'AI-2', 'AI-3')),
                evaluation_type TEXT NOT NULL CHECK (evaluation_type IN ('self_evaluation', 'adaptive_improvement')),
                score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
                report_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_evaluation_runs_core_created ON evaluation_runs(core, created_at)",
        ),
        22: (
            """CREATE TABLE IF NOT EXISTS task_attempts (
                task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                attempt_number INTEGER NOT NULL,
                worker_id TEXT NOT NULL,
                started_at TEXT NOT NULL,
                lease_expires_at TEXT NOT NULL,
                finished_at TEXT,
                outcome TEXT,
                error_message TEXT,
                PRIMARY KEY(task_id, attempt_number)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_task_attempts_task_started ON task_attempts(task_id, started_at)",
        ),
    }


def initialize() -> None:
    with connect() as db:
        # Serialize schema upgrades across processes before reading migration state.
        # PostgreSQL releases the transaction-scoped lock on commit/rollback.
        # SQLite's IMMEDIATE transaction reserves the writer slot before DDL begins.
        if _uses_postgres():
            _execute(db, "SELECT pg_advisory_xact_lock(734921806)")
        else:
            db.execute("BEGIN IMMEDIATE")
        _execute(db, """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        applied = {
            row["version"]
            for row in _execute(db, "SELECT version FROM schema_migrations").fetchall()
        }
        for version, statements in sorted(_migration_plan().items()):
            if version in applied:
                continue
            for statement in statements:
                _execute(db, statement)
            _execute(
                db,
                "INSERT INTO schema_migrations (version) VALUES (?)",
                (version,),
            )
        legacy_rows = _execute(
            db,
            """SELECT snapshot_id, result_json FROM knowledge_review_syntheses
               WHERE result_fingerprint IS NULL""",
        ).fetchall()
        for row in legacy_rows:
            fingerprint = hashlib.sha256(row["result_json"].encode("utf-8")).hexdigest()
            _execute(
                db,
                """UPDATE knowledge_review_syntheses
                   SET result_fingerprint = ? WHERE snapshot_id = ? AND result_fingerprint IS NULL""",
                (fingerprint, row["snapshot_id"]),
            )



def migration_status() -> dict[str, Any]:
    """Return a read-only comparison of recorded and expected schema versions."""
    expected = sorted(_migration_plan())
    try:
        with connect() as db:
            rows = _execute(
                db, "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
    except Exception:
        return {
            "healthy": False,
            "history_available": False,
            "expected_versions": expected,
            "applied_versions": [],
            "missing_versions": expected,
            "unexpected_versions": [],
            "current_version": 0,
        }

    applied = sorted({int(row["version"]) for row in rows})
    expected_set = set(expected)
    applied_set = set(applied)
    missing = sorted(expected_set - applied_set)
    unexpected = sorted(applied_set - expected_set)
    return {
        "healthy": not missing and not unexpected and applied == expected,
        "history_available": True,
        "expected_versions": expected,
        "applied_versions": applied,
        "missing_versions": missing,
        "unexpected_versions": unexpected,
        "current_version": max(applied, default=0),
    }



def database_integrity_check() -> dict[str, Any]:
    """Run read-only engine integrity checks without returning database contents."""
    try:
        with connect() as db:
            if _uses_postgres():
                rows = _execute(
                    db,
                    """SELECT COUNT(*) AS count FROM pg_constraint
                       WHERE contype = 'f' AND NOT convalidated""",
                ).fetchone()
                unvalidated_foreign_keys = int(rows["count"])
                return {
                    "healthy": unvalidated_foreign_keys == 0,
                    "engine": "postgresql",
                    "unvalidated_foreign_key_constraints": unvalidated_foreign_keys,
                    "checks": ["connection", "foreign_key_constraints_validated"],
                }

            quick_check = [row[0] for row in db.execute("PRAGMA quick_check").fetchall()]
            foreign_key_violations = [
                {
                    "table": row[0],
                    "rowid": row[1],
                    "parent": row[2],
                    "fkid": row[3],
                }
                for row in db.execute("PRAGMA foreign_key_check").fetchall()
            ]
        return {
            "healthy": quick_check == ["ok"] and not foreign_key_violations,
            "engine": "sqlite",
            "quick_check": quick_check,
            "foreign_key_violations": foreign_key_violations,
            "checks": ["quick_check", "foreign_key_check"],
        }
    except Exception:
        return {
            "healthy": False,
            "engine": "postgresql" if _uses_postgres() else "sqlite",
            "checks": [],
            "error": "integrity_check_unavailable",
        }


def list_memories(core: str) -> list[dict[str, Any]]:
    with connect() as db:
        rows = _execute(
            db,
            "SELECT memory_key, content, created_at, updated_at FROM memories WHERE core = ? ORDER BY updated_at DESC",
            (core,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_memory(core: str, memory_key: str) -> dict[str, Any] | None:
    with connect() as db:
        row = _execute(
            db,
            "SELECT memory_key, content, created_at, updated_at FROM memories WHERE core = ? AND memory_key = ?",
            (core, memory_key),
        ).fetchone()
    return _row_dict(row)


def save_memory(core: str, memory_key: str, content: str) -> dict[str, Any]:
    with connect() as db:
        _execute(db, """
            INSERT INTO memories (core, memory_key, content)
            VALUES (?, ?, ?)
            ON CONFLICT(core, memory_key) DO UPDATE SET
                content = excluded.content,
                updated_at = CURRENT_TIMESTAMP
        """, (core, memory_key, content))
    result = get_memory(core, memory_key)
    if result is None:
        raise RuntimeError("Memory write did not persist")
    return result


def delete_memory(core: str, memory_key: str) -> bool:
    with connect() as db:
        cursor = _execute(
            db,
            "DELETE FROM memories WHERE core = ? AND memory_key = ?",
            (core, memory_key),
        )
    return cursor.rowcount > 0


def create_core_message(
    message_id: str,
    sender_core: str,
    recipient_core: str,
    payload: dict[str, Any],
    task_id: str | None = None,
) -> dict[str, Any]:
    """Create a message once; exact retries with the same ID return the original."""
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    with connect() as db:
        _execute(
            db,
            """INSERT INTO core_messages
               (message_id, sender_core, recipient_core, task_id, payload_json)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(message_id) DO NOTHING""",
            (message_id, sender_core, recipient_core, task_id, payload_json),
        )
        row = _execute(
            db,
            """SELECT sender_core, recipient_core, task_id, payload_json
               FROM core_messages WHERE message_id = ?""",
            (message_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Message insert did not persist")
        if (
            row["sender_core"] != sender_core
            or row["recipient_core"] != recipient_core
            or row["task_id"] != task_id
            or json.loads(row["payload_json"]) != payload
        ):
            raise ValueError("message_id already exists with different content")
    return get_core_message(message_id) or {}


def get_core_message(message_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = _execute(
            db,
            """SELECT message_id, sender_core, recipient_core, task_id,
                      payload_json, status, created_at, acknowledged_at
               FROM core_messages WHERE message_id = ?""",
            (message_id,),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["payload"] = json.loads(result.pop("payload_json"))
    return result


def list_core_messages(recipient_core: str, limit: int = 100) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(limit, 200))
    with connect() as db:
        rows = _execute(
            db,
            """SELECT message_id, sender_core, recipient_core, task_id,
                      payload_json, status, created_at, acknowledged_at
               FROM core_messages
               WHERE recipient_core = ? AND status = 'pending'
               ORDER BY created_at ASC LIMIT ?""",
            (recipient_core, bounded_limit),
        ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        results.append(item)
    return results



def list_all_core_messages(limit: int = 100) -> list[dict[str, Any]]:
    """Return a bounded admin view of message traffic, including acknowledged handoffs."""
    bounded_limit = max(1, min(int(limit), 200))
    with connect() as db:
        rows = _execute(
            db,
            """SELECT message_id, sender_core, recipient_core, task_id,
                      payload_json, status, created_at, acknowledged_at
               FROM core_messages
               ORDER BY created_at DESC, message_id DESC LIMIT ?""",
            (bounded_limit,),
        ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        results.append(item)
    return results



def acknowledge_core_message(message_id: str, recipient_core: str) -> dict[str, Any] | None:
    """Acknowledge a message safely; repeated acknowledgements are idempotent."""
    with connect() as db:
        cursor = _execute(
            db,
            """UPDATE core_messages
               SET status = 'acknowledged', acknowledged_at = CURRENT_TIMESTAMP
               WHERE message_id = ? AND recipient_core = ? AND status = 'pending'""",
            (message_id, recipient_core),
        )
        if cursor.rowcount == 0:
            row = _execute(
                db,
                """SELECT message_id FROM core_messages
                   WHERE message_id = ? AND recipient_core = ? AND status = 'acknowledged'""",
                (message_id, recipient_core),
            ).fetchone()
            if row is None:
                return None
    return get_core_message(message_id)



def create_research_review(message_id: str, claim_key: str, review: dict[str, Any]) -> dict[str, Any] | None:
    with connect() as db:
        cursor = _execute(
            db,
            """INSERT INTO research_reviews
               (message_id, claim_key, reviewer_core, review_json)
               VALUES (?, ?, 'AI-1', ?)
               ON CONFLICT(message_id) DO NOTHING""",
            (message_id, claim_key, json.dumps(review, ensure_ascii=False)),
        )
        if cursor.rowcount == 0:
            return None
    return get_research_review(message_id)


def create_research_review_return(message_id: str, outbound_message_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Atomically create one AI-1 -> AI-3 reply for a stored review."""
    with connect() as db:
        review = _execute(db, "SELECT returned_message_id FROM research_reviews WHERE message_id = ?", (message_id,)).fetchone()
        if review is None or review["returned_message_id"] is not None:
            return None
        _execute(
            db,
            """INSERT INTO core_messages
               (message_id, sender_core, recipient_core, task_id, payload_json)
               VALUES (?, 'AI-1', 'AI-3', ?, ?)""",
            (outbound_message_id, message_id, json.dumps(payload, ensure_ascii=False)),
        )
        updated = _execute(
            db,
            """UPDATE research_reviews SET returned_message_id = ?
               WHERE message_id = ? AND returned_message_id IS NULL""",
            (outbound_message_id, message_id),
        )
        if updated.rowcount == 0:
            _execute(db, "DELETE FROM core_messages WHERE message_id = ?", (outbound_message_id,))
            return None
    return get_core_message(outbound_message_id)


def get_research_review(message_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = _execute(
            db,
            """SELECT message_id, claim_key, reviewer_core, review_json, created_at
               FROM research_reviews WHERE message_id = ?""",
            (message_id,),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["review"] = json.loads(result.pop("review_json"))
    return result


def create_proposal(core: str, title: str, description: str) -> dict[str, Any]:
    with connect() as db:
        if _uses_postgres():
            row = _execute(
                db,
                "INSERT INTO evolution_proposals (core, title, description) VALUES (?, ?, ?) RETURNING id",
                (core, title, description),
            ).fetchone()
            proposal_id = row["id"]
        else:
            cursor = _execute(
                db,
                "INSERT INTO evolution_proposals (core, title, description) VALUES (?, ?, ?)",
                (core, title, description),
            )
            proposal_id = cursor.lastrowid
        row = _execute(
            db,
            "SELECT id, core, title, description, status, created_at FROM evolution_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()
    result = _row_dict(row)
    if result is None:
        raise RuntimeError("Evolution proposal write did not persist")
    return result


def list_proposals(status: str | None = None) -> list[dict[str, Any]]:
    with connect() as db:
        if status:
            rows = _execute(
                db,
                "SELECT id, core, title, description, status, created_at, reviewed_at FROM evolution_proposals WHERE status = ? ORDER BY id DESC",
                (status,),
            ).fetchall()
        else:
            rows = _execute(
                db,
                "SELECT id, core, title, description, status, created_at, reviewed_at FROM evolution_proposals ORDER BY id DESC",
            ).fetchall()
    return [dict(row) for row in rows]


def review_proposal(proposal_id: int, decision: str) -> dict[str, Any] | None:
    with connect() as db:
        cursor = _execute(
            db,
            "UPDATE evolution_proposals SET status = ?, reviewed_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending'",
            (decision, proposal_id),
        )
        if cursor.rowcount == 0:
            return None
        row = _execute(
            db,
            "SELECT id, core, title, description, status, created_at, reviewed_at FROM evolution_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()
    return _row_dict(row)



def record_audit_event(
    event_type: str,
    actor_scope: str,
    core: str | None = None,
    resource_key: str | None = None,
) -> None:
    """Record metadata only; never store credentials or submitted content."""
    with connect() as db:
        _execute(
            db,
            "INSERT INTO audit_events (event_type, actor_scope, core, resource_key) VALUES (?, ?, ?, ?)",
            (event_type, actor_scope, core, resource_key),
        )


def list_audit_events(limit: int = 100) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(limit, 500))
    with connect() as db:
        rows = _execute(
            db,
            "SELECT id, event_type, actor_scope, core, resource_key, created_at FROM audit_events ORDER BY id DESC LIMIT ?",
            (bounded_limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def check_connection() -> bool:
    with connect() as db:
        row = _execute(db, "SELECT 1 AS ready").fetchone()
    return bool(row and row["ready"] == 1)



def create_task(
    task_id: str,
    task_type: str,
    assigned_core: str,
    objective: str,
    constraints: list[str],
    status: str = "planned_not_dispatched",
    dependencies: list[str] | None = None,
) -> dict[str, Any]:
    dependency_ids = list(dict.fromkeys(dependencies or []))
    if task_id in dependency_ids:
        raise ValueError("A task cannot depend on itself")
    with connect() as db:
        _execute(
            db,
            """INSERT INTO tasks
               (task_id, task_type, assigned_core, objective, constraints_json, status)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (task_id, task_type, assigned_core, objective, json.dumps(constraints), status),
        )
        for dependency_id in dependency_ids:
            _execute(
                db,
                "INSERT INTO task_dependencies (task_id, depends_on_task_id) VALUES (?, ?)",
                (task_id, dependency_id),
            )
    result = get_task(task_id)
    if result is None:
        raise RuntimeError("Task write did not persist")
    return result


def _task_dict(row: Any) -> dict[str, Any] | None:
    result = _row_dict(row)
    if result is None:
        return None
    result["constraints"] = json.loads(result.pop("constraints_json"))
    result["result"] = json.loads(result.pop("result_json")) if result.get("result_json") else None
    result.pop("result_json", None)
    # SQLite returns 0/1 while PostgreSQL returns bool.
    result["cancel_requested"] = bool(result.get("cancel_requested", False))
    return result


def get_task_dependencies(task_id: str) -> list[dict[str, str]]:
    with connect() as db:
        rows = _execute(
            db,
            """SELECT d.depends_on_task_id, t.status
               FROM task_dependencies d
               LEFT JOIN tasks t ON t.task_id = d.depends_on_task_id
               WHERE d.task_id = ?
               ORDER BY d.depends_on_task_id""",
            (task_id,),
        ).fetchall()
    return [
        {"task_id": row["depends_on_task_id"], "status": row["status"] or "missing"}
        for row in rows
    ]


def get_task(task_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = _execute(
            db,
            """SELECT task_id, task_type, assigned_core, objective,
                      constraints_json, status, created_at, worker_id,
                      lease_expires_at, attempt_count, result_json, error_message, finished_at, cancel_requested
               FROM tasks WHERE task_id = ?""",
            (task_id,),
        ).fetchone()
    return _task_dict(row)


def list_task_attempts(task_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Return bounded chronological execution history for one task."""
    bounded_limit = max(1, min(int(limit), 100))
    with connect() as db:
        rows = _execute(
            db,
            """SELECT task_id, attempt_number, worker_id, started_at,
                      lease_expires_at, finished_at, outcome, error_message
               FROM task_attempts WHERE task_id = ?
               ORDER BY attempt_number DESC LIMIT ?""",
            (task_id, bounded_limit),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def list_tasks(status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(limit, 500))
    with connect() as db:
        if status:
            rows = _execute(
                db,
                """SELECT task_id, task_type, assigned_core, objective,
                          constraints_json, status, created_at, worker_id,
                          lease_expires_at, attempt_count, result_json, error_message, finished_at, cancel_requested
                   FROM tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?""",
                (status, bounded_limit),
            ).fetchall()
        else:
            rows = _execute(
                db,
                """SELECT task_id, task_type, assigned_core, objective,
                          constraints_json, status, created_at, worker_id,
                          lease_expires_at, attempt_count, result_json, error_message, finished_at, cancel_requested
                   FROM tasks ORDER BY created_at DESC LIMIT ?""",
                (bounded_limit,),
            ).fetchall()
    return [_task_dict(row) for row in rows]




def task_operations_summary() -> dict[str, Any]:
    """Return all-time task, lease, and measured worker-attempt analytics."""
    now_text = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        rows = _execute(
            db,
            """SELECT status, COUNT(*) AS count,
                      SUM(CASE WHEN attempt_count > 1 THEN 1 ELSE 0 END) AS retried_count,
                      SUM(CASE WHEN status = 'worker_claimed' THEN 1 ELSE 0 END) AS claimed_count,
                      SUM(CASE WHEN status = 'worker_claimed'
                                AND lease_expires_at IS NOT NULL
                                AND lease_expires_at <= ? THEN 1 ELSE 0 END) AS expired_count,
                      SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_count
               FROM tasks GROUP BY status""",
            (now_text,),
        ).fetchall()
        attempt_rows = _execute(
            db,
            """SELECT a.worker_id, t.assigned_core, a.started_at, a.finished_at, a.outcome
               FROM task_attempts a
               JOIN tasks t ON t.task_id = a.task_id""",
        ).fetchall()

    status_counts = {row["status"]: int(row["count"]) for row in rows}
    worker_stats: dict[str, dict[str, Any]] = {}
    core_stats: dict[str, dict[str, Any]] = {}
    durations: list[float] = []
    completed = failed = active = cancelled = expired = 0
    for attempt in attempt_rows:
        outcome = attempt["outcome"]
        if outcome == "completed":
            completed += 1
        elif outcome == "failed":
            failed += 1
        elif outcome == "cancelled":
            cancelled += 1
        elif outcome == "lease_expired":
            expired += 1
        elif outcome is None:
            active += 1
        started = attempt["started_at"]
        finished = attempt["finished_at"]
        if finished and started:
            try:
                seconds = (datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds()
                if seconds >= 0:
                    durations.append(seconds)
            except (TypeError, ValueError):
                pass
        for key, collection in (("worker_id", worker_stats), ("assigned_core", core_stats)):
            name = str(attempt[key] or "unknown")
            stats = collection.setdefault(name, {
                "attempts": 0, "completed": 0, "failed": 0,
                "cancelled": 0, "lease_expired": 0, "in_progress": 0,
            })
            stats["attempts"] += 1
            if outcome in ("completed", "failed", "cancelled", "lease_expired"):
                stats[outcome] += 1
            elif outcome is None:
                stats["in_progress"] += 1

    def finalize_stats(collection: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        for stats in collection.values():
            finished_count = stats["completed"] + stats["failed"]
            stats["success_rate_percent"] = round(stats["completed"] * 100 / finished_count, 1) if finished_count else None
        return collection

    durations.sort()
    average_duration = round(sum(durations) / len(durations), 2) if durations else None
    return {
        "total": sum(status_counts.values()),
        "by_status": status_counts,
        "retried_tasks": sum(int(row["retried_count"] or 0) for row in rows),
        "active_worker_leases": sum(int(row["claimed_count"] or 0) for row in rows),
        "expired_worker_leases": sum(int(row["expired_count"] or 0) for row in rows),
        "failed_tasks": status_counts.get("failed", 0),
        "attempts": {
            "total": len(attempt_rows), "completed": completed, "failed": failed,
            "cancelled": cancelled, "lease_expired": expired, "in_progress": active,
            "success_rate_percent": round(completed * 100 / (completed + failed), 1) if completed + failed else None,
            "average_duration_seconds": average_duration,
        },
        "by_worker": finalize_stats(worker_stats),
        "by_core": finalize_stats(core_stats),
        "generated_at": now_text,
        "scope": "all_tasks",
    }

def list_tasks_for_plan(plan_id: str) -> list[dict[str, Any]]:
    """Fetch every task belonging to a plan without the general list limit."""
    marker = f"%orchestrator_plan_id={plan_id}%"
    with connect() as db:
        rows = _execute(
            db,
            """SELECT task_id, task_type, assigned_core, objective,
                      constraints_json, status, created_at, worker_id,
                      lease_expires_at, attempt_count, result_json, error_message, finished_at, cancel_requested
               FROM tasks WHERE constraints_json LIKE ? ORDER BY created_at ASC""",
            (marker,),
        ).fetchall()
    return [_task_dict(row) for row in rows]


def transition_task(
    task_id: str,
    allowed_statuses: list[str],
    new_status: str,
) -> dict[str, Any] | None:
    """Atomically change a task only when its current status is allowed."""
    if not allowed_statuses:
        return None
    placeholders = ", ".join("?" for _ in allowed_statuses)
    with connect() as db:
        cursor = _execute(
            db,
            f"UPDATE tasks SET status = ? WHERE task_id = ? AND status IN ({placeholders})",
            (new_status, task_id, *allowed_statuses),
        )
        if cursor.rowcount == 0:
            return None
    return get_task(task_id)



def request_task_cancellation(task_id: str) -> dict[str, Any] | None:
    """Set a cooperative cancellation flag for a currently leased task."""
    with connect() as db:
        cursor = _execute(
            db,
            """UPDATE tasks SET cancel_requested = TRUE
               WHERE task_id = ? AND status = 'worker_claimed'""",
            (task_id,),
        )
        if cursor.rowcount == 0:
            return None
    return get_task(task_id)


def acknowledge_task_cancellation(task_id: str, worker_id: str) -> dict[str, Any] | None:
    """Allow the active lease owner to acknowledge a requested cancellation."""
    now_text = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        cursor = _execute(
            db,
            """UPDATE tasks
               SET status = 'cancelled', finished_at = ?, lease_expires_at = NULL
               WHERE task_id = ? AND status = 'worker_claimed'
                 AND worker_id = ? AND lease_expires_at > ?
                 AND cancel_requested = TRUE""",
            (now_text, task_id, worker_id, now_text),
        )
        if cursor.rowcount == 0:
            return None
        _execute(
            db,
            """UPDATE task_attempts
               SET finished_at = ?, outcome = 'cancelled'
               WHERE task_id = ? AND worker_id = ? AND finished_at IS NULL""",
            (now_text, task_id, worker_id),
        )
    return get_task(task_id)


def renew_task_lease(
    task_id: str,
    worker_id: str,
    lease_seconds: int = 120,
) -> dict[str, Any] | None:
    """Extend a lease only for its current owner while the lease is still active."""
    now = datetime.now(timezone.utc)
    now_text = now.isoformat()
    expires_text = (now + timedelta(seconds=lease_seconds)).isoformat()
    with connect() as db:
        cursor = _execute(
            db,
            """UPDATE tasks
               SET lease_expires_at = ?
               WHERE task_id = ? AND status = 'worker_claimed'
                 AND worker_id = ? AND lease_expires_at > ?""",
            (expires_text, task_id, worker_id, now_text),
        )
        if cursor.rowcount == 0:
            return None
    return get_task(task_id)


def finish_task(
    task_id: str,
    worker_id: str,
    final_status: str,
    result: dict[str, Any] | None = None,
    error_message: str | None = None,
    retryable: bool = False,
    max_attempts: int = 3,
) -> dict[str, Any] | None:
    """Finish a task under its lease; retry only explicitly transient failures."""
    if final_status not in ("completed", "failed"):
        raise ValueError("final_status must be completed or failed")
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    now_text = datetime.now(timezone.utc).isoformat()
    result_json = json.dumps(result) if result is not None else None
    with connect() as db:
        current = _execute(
            db,
            """SELECT attempt_count, cancel_requested FROM tasks
               WHERE task_id = ? AND status = 'worker_claimed'
                 AND worker_id = ? AND lease_expires_at > ?""",
            (task_id, worker_id, now_text),
        ).fetchone()
        if current is None:
            return None
        should_retry = bool(
            final_status == "failed"
            and retryable
            and not current["cancel_requested"]
            and int(current["attempt_count"]) < max_attempts
        )
        next_status = "queued_waiting_for_worker" if should_retry else final_status
        cursor = _execute(
            db,
            """UPDATE tasks
               SET status = ?, result_json = ?, error_message = ?,
                   finished_at = ?, lease_expires_at = NULL,
                   worker_id = CASE WHEN ? THEN NULL ELSE worker_id END
               WHERE task_id = ? AND status = 'worker_claimed'
                 AND worker_id = ? AND lease_expires_at > ?""",
            (
                next_status, result_json, error_message,
                None if should_retry else now_text, should_retry,
                task_id, worker_id, now_text,
            ),
        )
        if cursor.rowcount == 0:
            return None
        _execute(
            db,
            """UPDATE task_attempts
               SET finished_at = ?, outcome = ?, error_message = ?
               WHERE task_id = ? AND worker_id = ? AND finished_at IS NULL""",
            (now_text, final_status, error_message, task_id, worker_id),
        )
    return get_task(task_id)


def claim_next_task(
    worker_id: str,
    lease_seconds: int = 120,
    max_attempts: int = 3,
) -> dict[str, Any] | None:
    """Lease the oldest eligible task and terminally fail exhausted expired leases."""
    if lease_seconds < 1 or max_attempts < 1:
        raise ValueError("lease_seconds and max_attempts must be positive")
    now = datetime.now(timezone.utc)
    now_text = now.isoformat()
    expires_text = (now + timedelta(seconds=lease_seconds)).isoformat()
    with connect() as db:
        # A worker that repeatedly disappears must not keep a task cycling forever.
        exhausted = _execute(
            db,
            """SELECT task_id FROM tasks
               WHERE status = 'worker_claimed'
                 AND lease_expires_at <= ?
                 AND attempt_count >= ?
                 AND cancel_requested = FALSE""",
            (now_text, max_attempts),
        ).fetchall()
        exhausted_ids = [row["task_id"] for row in exhausted]
        if exhausted_ids:
            placeholders = ", ".join("?" for _ in exhausted_ids)
            _execute(
                db,
                f"""UPDATE task_attempts
                    SET finished_at = ?, outcome = 'lease_expired',
                        error_message = 'Worker lease expired after maximum attempts'
                    WHERE task_id IN ({placeholders}) AND finished_at IS NULL""",
                (now_text, *exhausted_ids),
            )
            _execute(
                db,
                f"""UPDATE tasks
                    SET status = 'failed', finished_at = ?, lease_expires_at = NULL,
                        error_message = 'Worker lease expired after maximum attempts'
                    WHERE task_id IN ({placeholders}) AND status = 'worker_claimed'
                      AND lease_expires_at <= ? AND attempt_count >= ?
                      AND cancel_requested = FALSE""",
                (now_text, *exhausted_ids, now_text, max_attempts),
            )
        candidate = _execute(
            db,
            """SELECT t.task_id FROM tasks t
               WHERE (
                   t.status = 'queued_waiting_for_worker'
                   OR (t.status = 'worker_claimed' AND t.lease_expires_at <= ?)
               )
               AND NOT EXISTS (
                   SELECT 1
                   FROM task_dependencies d
                   LEFT JOIN tasks parent ON parent.task_id = d.depends_on_task_id
                   WHERE d.task_id = t.task_id
                     AND (parent.task_id IS NULL OR parent.status != 'completed')
               )
               ORDER BY t.created_at ASC LIMIT 1""",
            (now_text,),
        ).fetchone()
        if candidate is None:
            return None
        cursor = _execute(
            db,
            """UPDATE tasks
               SET status = 'worker_claimed', worker_id = ?,
                   lease_expires_at = ?, attempt_count = attempt_count + 1
               WHERE task_id = ? AND (
                   status = 'queued_waiting_for_worker'
                   OR (status = 'worker_claimed' AND lease_expires_at <= ?)
               )""",
            (worker_id, expires_text, candidate["task_id"], now_text),
        )
        if cursor.rowcount == 0:
            return None
        # A reclaimed lease closes the previous attempt instead of leaving it
        # falsely marked as currently running forever.
        _execute(
            db,
            """UPDATE task_attempts
               SET finished_at = ?, outcome = 'lease_expired'
               WHERE task_id = ? AND finished_at IS NULL""",
            (now_text, candidate["task_id"]),
        )
        claimed = _execute(
            db,
            "SELECT attempt_count FROM tasks WHERE task_id = ?",
            (candidate["task_id"],),
        ).fetchone()
        _execute(
            db,
            """INSERT INTO task_attempts
               (task_id, attempt_number, worker_id, started_at, lease_expires_at)
               VALUES (?, ?, ?, ?, ?)""",
            (candidate["task_id"], claimed["attempt_count"], worker_id, now_text, expires_text),
        )
        row = _execute(
            db,
            """SELECT task_id, task_type, assigned_core, objective,
                      constraints_json, status, created_at, worker_id,
                      lease_expires_at, attempt_count, result_json, error_message, finished_at, cancel_requested
               FROM tasks WHERE task_id = ?""",
            (candidate["task_id"],),
        ).fetchone()
    return _task_dict(row)



def record_improvement_observations(core: str, pattern_keys: list[str]) -> dict[str, int]:
    """Increment bounded, non-content pattern counters and return current counts."""
    counts: dict[str, int] = {}
    with connect() as db:
        for key in sorted(set(pattern_keys)):
            if not key or len(key) > 80:
                continue
            _execute(
                db,
                """INSERT INTO improvement_observations
                   (core, pattern_key, occurrence_count)
                   VALUES (?, ?, 1)
                   ON CONFLICT(core, pattern_key) DO UPDATE SET
                   occurrence_count = improvement_observations.occurrence_count + 1,
                   last_seen = CURRENT_TIMESTAMP""",
                (core, key),
            )
            row = _execute(
                db,
                "SELECT occurrence_count FROM improvement_observations WHERE core = ? AND pattern_key = ?",
                (core, key),
            ).fetchone()
            counts[key] = int(row["occurrence_count"])
    return counts


def save_research_evidence(
    evidence_id: str,
    canonical_url: str,
    title: str | None,
    publisher: str | None,
    published_at: str | None,
    content_sha256: str,
    extracted_text: str,
    claims: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Persist extracted text and structured claims; deduplicate identical URL/content."""
    with connect() as db:
        existing = _execute(
            db,
            """SELECT evidence_id, canonical_url, title, publisher, published_at,
                      content_sha256, extracted_text, created_at
               FROM research_evidence WHERE canonical_url = ? AND content_sha256 = ?""",
            (canonical_url, content_sha256),
        ).fetchone()
        created = existing is None
        if created:
            _execute(
                db,
                """INSERT INTO research_evidence
                   (evidence_id, canonical_url, title, publisher, published_at,
                    content_sha256, extracted_text)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (evidence_id, canonical_url, title, publisher, published_at,
                 content_sha256, extracted_text),
            )
            for key, value in claims.items():
                _execute(
                    db,
                    """INSERT INTO research_claims
                       (evidence_id, claim_key, value_json) VALUES (?, ?, ?)""",
                    (evidence_id, " ".join(str(key).casefold().split()), json.dumps(value, ensure_ascii=False)),
                )
            row = _execute(
                db,
                """SELECT evidence_id, canonical_url, title, publisher, published_at,
                          content_sha256, extracted_text, created_at
                   FROM research_evidence WHERE evidence_id = ?""",
                (evidence_id,),
            ).fetchone()
        else:
            row = existing
    result = dict(row)
    with connect() as db:
        claim_rows = _execute(
            db,
            "SELECT claim_key, value_json, evidence_excerpt, support_status FROM research_claims WHERE evidence_id = ? ORDER BY claim_key",
            (result["evidence_id"],),
        ).fetchall()
    result["claims"] = {
        item["claim_key"]: json.loads(item["value_json"]) for item in claim_rows
    }
    result["duplicate"] = not created
    return result, created


def list_research_evidence(limit: int = 50) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(limit, 200))
    with connect() as db:
        rows = _execute(
            db,
            """SELECT evidence_id, canonical_url, title, publisher, published_at,
                      content_sha256, created_at
               FROM research_evidence ORDER BY created_at DESC LIMIT ?""",
            (bounded_limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_research_evidence(evidence_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = _execute(
            db,
            """SELECT evidence_id, canonical_url, title, publisher, published_at,
                      content_sha256, extracted_text, created_at
               FROM research_evidence WHERE evidence_id = ?""",
            (evidence_id,),
        ).fetchone()
        if row is None:
            return None
        claims = _execute(
            db,
            "SELECT claim_key, value_json, evidence_excerpt, support_status FROM research_claims WHERE evidence_id = ? ORDER BY claim_key",
            (evidence_id,),
        ).fetchall()
    result = dict(row)
    result["claims"] = {item["claim_key"]: json.loads(item["value_json"]) for item in claims}
    result["claim_evidence"] = [
        {"claim_key": item["claim_key"], "support_status": item["support_status"], "evidence_excerpt": item["evidence_excerpt"]}
        for item in claims
    ]
    return result


def compare_research_claims(claim_key: str) -> dict[str, Any]:
    normalized_key = " ".join(claim_key.casefold().split())
    with connect() as db:
        rows = _execute(
            db,
            """SELECT e.evidence_id, e.canonical_url, e.title, e.publisher,
                      e.published_at, e.content_sha256,
                      c.value_json, c.evidence_excerpt, c.support_status
               FROM research_claims c
               JOIN research_evidence e ON e.evidence_id = c.evidence_id
               WHERE c.claim_key = ? ORDER BY e.created_at ASC""",
            (normalized_key,),
        ).fetchall()
    entries = [
        {
            "evidence_id": row["evidence_id"],
            "url": row["canonical_url"],
            "title": row["title"],
            "publisher": row["publisher"],
            "published_at": row["published_at"],
            "content_sha256": row["content_sha256"],
            "value": json.loads(row["value_json"]),
            "support_status": row["support_status"],
            "evidence_excerpt": row["evidence_excerpt"],
        }
        for row in rows
    ]
    distinct_values = {json.dumps(item["value"], sort_keys=True, ensure_ascii=False) for item in entries}
    return {
        "claim_key": normalized_key,
        "evidence_count": len(entries),
        "entries": entries,
        "status": "conflicting_submitted_values" if len(distinct_values) > 1 else (
            "single_submitted_value" if entries else "no_evidence"
        ),
        "verified": False,
    }


def assess_research_claim_evidence(evidence_id: str, claim_key: str, excerpt: str) -> dict[str, Any] | None:
    """Check whether an excerpt occurs in stored source text and contains the stored value."""
    normalized_key = " ".join(claim_key.casefold().split())
    normalize = lambda value: " ".join(str(value).casefold().split())
    with connect() as db:
        row = _execute(
            db,
            """SELECT c.value_json, e.extracted_text
               FROM research_claims c
               JOIN research_evidence e ON e.evidence_id = c.evidence_id
               WHERE c.evidence_id = ? AND c.claim_key = ?""",
            (evidence_id, normalized_key),
        ).fetchone()
        if row is None:
            return None
        candidate = normalize(excerpt)
        if not candidate or candidate not in normalize(row["extracted_text"]):
            status, stored_excerpt = "excerpt_not_found", None
        else:
            value = json.loads(row["value_json"])
            if isinstance(value, (dict, list)) or value is None:
                value_text = json.dumps(value, ensure_ascii=False, sort_keys=True)
            elif isinstance(value, bool):
                value_text = "true" if value else "false"
            else:
                value_text = str(value)
            status = "textual_value_match" if normalize(value_text) in candidate else "excerpt_found_value_not_found"
            stored_excerpt = excerpt.strip() if status == "textual_value_match" else None
        _execute(
            db,
            """UPDATE research_claims
               SET evidence_excerpt = ?, support_status = ?
               WHERE evidence_id = ? AND claim_key = ?""",
            (stored_excerpt, status, evidence_id, normalized_key),
        )
    return {
        "evidence_id": evidence_id,
        "claim_key": normalized_key,
        "value": json.loads(row["value_json"]),
        "support_status": status,
        "evidence_excerpt": stored_excerpt,
        "textual_match_only": True,
        "verified": False,
    }



def save_consensus_evaluation(
    evaluation_id: str,
    decision_id: str,
    ballot_message_ids: list[str],
    result: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Persist one deterministic consensus evaluation; repeated IDs are idempotent."""
    with connect() as db:
        cursor = _execute(
            db,
            """INSERT INTO consensus_evaluations
               (evaluation_id, decision_id, ballot_message_ids_json, result_json)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(evaluation_id) DO NOTHING""",
            (
                evaluation_id,
                decision_id,
                json.dumps(ballot_message_ids, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False),
            ),
        )
        created = cursor.rowcount > 0
        row = _execute(
            db,
            """SELECT evaluation_id, decision_id, ballot_message_ids_json,
                      result_json, created_at
               FROM consensus_evaluations WHERE evaluation_id = ?""",
            (evaluation_id,),
        ).fetchone()
    if row is None:
        raise RuntimeError("Consensus evaluation did not persist")
    item = dict(row)
    item["ballot_message_ids"] = json.loads(item.pop("ballot_message_ids_json"))
    item["consensus"] = json.loads(item.pop("result_json"))
    return item, created



def create_decision_review(
    review_id: str,
    evaluation_id: str,
    outcome: str,
    summary: str,
    reviewer_scope: str,
) -> dict[str, Any] | None:
    with connect() as db:
        cursor = _execute(
            db,
            """INSERT INTO decision_reviews
               (review_id, evaluation_id, outcome, summary, reviewer_scope)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(review_id) DO NOTHING""",
            (review_id, evaluation_id, outcome, summary, reviewer_scope),
        )
        if cursor.rowcount == 0:
            return None
        row = _execute(
            db,
            """SELECT review_id, evaluation_id, outcome, summary, reviewer_scope, created_at
               FROM decision_reviews WHERE review_id = ?""",
            (review_id,),
        ).fetchone()
    return _row_dict(row)


def list_decision_reviews(evaluation_id: str) -> list[dict[str, Any]]:
    with connect() as db:
        rows = _execute(
            db,
            """SELECT review_id, evaluation_id, outcome, summary, reviewer_scope, created_at
               FROM decision_reviews WHERE evaluation_id = ?
               ORDER BY created_at ASC, review_id ASC""",
            (evaluation_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_consensus_evaluations(decision_id: str, limit: int = 50) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(limit, 100))
    with connect() as db:
        rows = _execute(
            db,
            """SELECT evaluation_id, decision_id, ballot_message_ids_json,
                      result_json, created_at
               FROM consensus_evaluations
               WHERE decision_id = ? ORDER BY created_at DESC, evaluation_id DESC LIMIT ?""",
            (decision_id, bounded_limit),
        ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["ballot_message_ids"] = json.loads(item.pop("ballot_message_ids_json"))
        item["consensus"] = json.loads(item.pop("result_json"))
        results.append(item)
    return results


def create_knowledge_node(node_id, node_type, label, external_ref, metadata):
    with connect() as db:
        cursor = _execute(db, """INSERT INTO knowledge_nodes
            (node_id, node_type, label, external_ref, metadata_json)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (node_id, node_type, label, external_ref, json.dumps(metadata, ensure_ascii=False)))
        if cursor.rowcount == 0:
            return None
        row = _execute(db, """SELECT node_id, node_type, label, external_ref, metadata_json, created_at
            FROM knowledge_nodes WHERE node_id = ?""", (node_id,)).fetchone()
    item = dict(row)
    item["metadata"] = json.loads(item.pop("metadata_json"))
    return item


def create_knowledge_edge(edge_id, source_node_id, target_node_id, relation_type, metadata):
    with connect() as db:
        found = _execute(
            db,
            "SELECT COUNT(*) AS total FROM knowledge_nodes WHERE node_id IN (?, ?)",
            (source_node_id, target_node_id),
        ).fetchone()["total"]
        if found != 2:
            raise LookupError("Source or target knowledge node does not exist")
        cursor = _execute(db, """INSERT INTO knowledge_edges
            (edge_id, source_node_id, target_node_id, relation_type, metadata_json)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (edge_id, source_node_id, target_node_id, relation_type, json.dumps(metadata, ensure_ascii=False)))
        if cursor.rowcount == 0:
            return None
        row = _execute(db, """SELECT edge_id, source_node_id, target_node_id, relation_type, metadata_json, created_at
            FROM knowledge_edges WHERE edge_id = ?""", (edge_id,)).fetchone()
    item = dict(row)
    item["metadata"] = json.loads(item.pop("metadata_json"))
    return item




def create_knowledge_review_request(request_id, node_id, assigned_core, review_role, payload):
    with connect() as db:
        cursor = _execute(db, """INSERT INTO knowledge_review_requests
            (request_id, node_id, assigned_core, review_role, payload_json)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT(node_id, assigned_core) DO NOTHING""",
            (request_id, node_id, assigned_core, review_role, json.dumps(payload, ensure_ascii=False)))
        created = cursor.rowcount > 0
        row = _execute(db, """SELECT request_id, node_id, assigned_core, review_role,
            payload_json, status, created_at, acknowledged_at
            FROM knowledge_review_requests WHERE node_id = ? AND assigned_core = ?""",
            (node_id, assigned_core)).fetchone()
    if row is None:
        return None, False
    item = dict(row)
    item["payload"] = json.loads(item.pop("payload_json"))
    return item, created


def list_knowledge_review_requests(assigned_core, limit=100):
    bounded = max(1, min(int(limit), 200))
    with connect() as db:
        rows = _execute(db, """SELECT request_id, node_id, assigned_core, review_role,
            payload_json, status, created_at, acknowledged_at
            FROM knowledge_review_requests
            WHERE assigned_core = ? AND status = 'pending'
            ORDER BY created_at, request_id LIMIT ?""", (assigned_core, bounded)).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        results.append(item)
    return results


def acknowledge_knowledge_review_request(request_id, assigned_core):
    with connect() as db:
        cursor = _execute(db, """UPDATE knowledge_review_requests
            SET status = 'acknowledged', acknowledged_at = CURRENT_TIMESTAMP
            WHERE request_id = ? AND assigned_core = ? AND status = 'pending'""",
            (request_id, assigned_core))
        if cursor.rowcount == 0:
            return None
        row = _execute(db, """SELECT request_id, node_id, assigned_core, review_role,
            payload_json, status, created_at, acknowledged_at
            FROM knowledge_review_requests WHERE request_id = ?""", (request_id,)).fetchone()
    item = dict(row)
    item["payload"] = json.loads(item.pop("payload_json"))
    return item


def summarize_knowledge_conflicts(node_id, limit=100):
    bounded = max(1, min(int(limit), 100))
    with connect() as db:
        node = _execute(db, """SELECT node_id, node_type, label, external_ref, metadata_json, created_at
            FROM knowledge_nodes WHERE node_id = ?""", (node_id,)).fetchone()
        if node is None:
            return None
        counts = _execute(db, """SELECT relation_type, COUNT(*) AS total
            FROM knowledge_edges
            WHERE (source_node_id = ? OR target_node_id = ?)
              AND relation_type IN ('supports', 'contradicts')
            GROUP BY relation_type""", (node_id, node_id)).fetchall()
        rows = _execute(db, """SELECT e.edge_id, e.source_node_id, e.target_node_id,
            e.relation_type, e.metadata_json, e.created_at,
            n.node_id AS related_node_id, n.node_type AS related_node_type,
            n.label AS related_node_label, n.external_ref AS related_node_external_ref,
            n.metadata_json AS related_node_metadata_json, n.created_at AS related_node_created_at
            FROM knowledge_edges e
            JOIN knowledge_nodes n ON n.node_id = CASE
                WHEN e.source_node_id = ? THEN e.target_node_id ELSE e.source_node_id END
            WHERE (e.source_node_id = ? OR e.target_node_id = ?)
              AND e.relation_type IN ('supports', 'contradicts')
            ORDER BY e.relation_type, e.edge_id LIMIT ?""",
            (node_id, node_id, node_id, bounded)).fetchall()
    totals = {row["relation_type"]: row["total"] for row in counts}
    result_node = dict(node)
    result_node["metadata"] = json.loads(result_node.pop("metadata_json"))
    supporting, contradicting = [], []
    for row in rows:
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json"))
        item["related_node"] = {
            "node_id": item.pop("related_node_id"),
            "node_type": item.pop("related_node_type"),
            "label": item.pop("related_node_label"),
            "external_ref": item.pop("related_node_external_ref"),
            "metadata": json.loads(item.pop("related_node_metadata_json")),
            "created_at": item.pop("related_node_created_at"),
        }
        (supporting if item["relation_type"] == "supports" else contradicting).append(item)
    support_count = totals.get("supports", 0)
    contradiction_count = totals.get("contradicts", 0)
    if support_count and contradiction_count:
        status = "recorded_conflict"
    elif support_count:
        status = "support_only"
    elif contradiction_count:
        status = "contradiction_only"
    else:
        status = "no_recorded_evidence"
    return {
        "node": result_node,
        "status": status,
        "support_count": support_count,
        "contradiction_count": contradiction_count,
        "supporting_edges": supporting,
        "contradicting_edges": contradicting,
        "returned_edge_count": len(rows),
        "limit": bounded,
        "truncated": len(rows) < support_count + contradiction_count,
        "semantic_analysis_performed": False,
        "factual_accuracy_verified": False,
    }

def get_knowledge_neighborhood(node_id, limit=50):
    bounded = max(1, min(limit, 100))
    with connect() as db:
        node = _execute(db, "SELECT node_id, node_type, label, external_ref, metadata_json, created_at FROM knowledge_nodes WHERE node_id = ?", (node_id,)).fetchone()
        if node is None:
            return None
        outgoing = _execute(db, """SELECT e.edge_id, e.source_node_id, e.target_node_id, e.relation_type, e.metadata_json, e.created_at,
            n.node_id AS neighbor_id, n.node_type AS neighbor_type, n.label AS neighbor_label,
            n.external_ref AS neighbor_external_ref, n.metadata_json AS neighbor_metadata_json, n.created_at AS neighbor_created_at
            FROM knowledge_edges e JOIN knowledge_nodes n ON n.node_id=e.target_node_id
            WHERE e.source_node_id=? ORDER BY e.created_at,e.edge_id LIMIT ?""", (node_id,bounded)).fetchall()
        incoming = _execute(db, """SELECT e.edge_id, e.source_node_id, e.target_node_id, e.relation_type, e.metadata_json, e.created_at,
            n.node_id AS neighbor_id, n.node_type AS neighbor_type, n.label AS neighbor_label,
            n.external_ref AS neighbor_external_ref, n.metadata_json AS neighbor_metadata_json, n.created_at AS neighbor_created_at
            FROM knowledge_edges e JOIN knowledge_nodes n ON n.node_id=e.source_node_id
            WHERE e.target_node_id=? ORDER BY e.created_at,e.edge_id LIMIT ?""", (node_id,bounded)).fetchall()
    result_node=dict(node)
    result_node["metadata"]=json.loads(result_node.pop("metadata_json"))
    def unpack(row):
        item=dict(row)
        item["metadata"]=json.loads(item.pop("metadata_json"))
        item["node"]={"node_id":item.pop("neighbor_id"),"node_type":item.pop("neighbor_type"),
            "label":item.pop("neighbor_label"),"external_ref":item.pop("neighbor_external_ref"),
            "metadata":json.loads(item.pop("neighbor_metadata_json")),"created_at":item.pop("neighbor_created_at")}
        return item
    return {"node":result_node,"outgoing":[unpack(x) for x in outgoing],
            "incoming":[unpack(x) for x in incoming],"traversal_depth":1}


def get_knowledge_node_by_external_ref(node_type, external_ref):
    with connect() as db:
        row = _execute(db, """SELECT node_id, node_type, label, external_ref, metadata_json, created_at
            FROM knowledge_nodes WHERE node_type = ? AND external_ref = ?""",
            (node_type, external_ref)).fetchone()
    if row is None:
        return None
    item = dict(row)
    item["metadata"] = json.loads(item.pop("metadata_json"))
    return item


def traverse_knowledge_graph(start_node_id, depth=2, max_nodes=100):
    bounded_depth = max(1, min(int(depth), 5))
    bounded_nodes = max(1, min(int(max_nodes), 200))
    with connect() as db:
        start = _execute(db, """SELECT node_id, node_type, label, external_ref, metadata_json, created_at
            FROM knowledge_nodes WHERE node_id = ?""", (start_node_id,)).fetchone()
        if start is None:
            return None
        def unpack_node(row, level):
            item = dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json"))
            item["depth"] = level
            return item
        nodes = {start_node_id: unpack_node(start, 0)}
        edges = {}
        frontier = [start_node_id]
        truncated = False
        for level in range(1, bounded_depth + 1):
            next_frontier = []
            for current_id in frontier:
                remaining = bounded_nodes - len(nodes)
                if remaining <= 0:
                    truncated = True
                    break
                rows = _execute(db, """SELECT e.edge_id, e.source_node_id, e.target_node_id,
                    e.relation_type, e.metadata_json, e.created_at,
                    n.node_id AS neighbor_id, n.node_type AS neighbor_type, n.label AS neighbor_label,
                    n.external_ref AS neighbor_external_ref, n.metadata_json AS neighbor_metadata_json,
                    n.created_at AS neighbor_created_at
                    FROM knowledge_edges e
                    JOIN knowledge_nodes n ON n.node_id = CASE
                        WHEN e.source_node_id = ? THEN e.target_node_id ELSE e.source_node_id END
                    WHERE e.source_node_id = ? OR e.target_node_id = ?
                    ORDER BY e.edge_id LIMIT ?""",
                    (current_id, current_id, current_id, bounded_nodes + 1)).fetchall()
                for row in rows:
                    edge = {key: row[key] for key in
                            ("edge_id", "source_node_id", "target_node_id", "relation_type", "created_at")}
                    edge["metadata"] = json.loads(row["metadata_json"])
                    edges[edge["edge_id"]] = edge
                    neighbor_id = row["neighbor_id"]
                    if neighbor_id not in nodes:
                        if len(nodes) >= bounded_nodes:
                            truncated = True
                            continue
                        neighbor = {
                            "node_id": neighbor_id, "node_type": row["neighbor_type"],
                            "label": row["neighbor_label"], "external_ref": row["neighbor_external_ref"],
                            "metadata": json.loads(row["neighbor_metadata_json"]),
                            "created_at": row["neighbor_created_at"], "depth": level,
                        }
                        nodes[neighbor_id] = neighbor
                        next_frontier.append(neighbor_id)
                if len(nodes) >= bounded_nodes:
                    truncated = True
                    break
            frontier = next_frontier
            if not frontier or len(nodes) >= bounded_nodes:
                break
    return {"start_node_id": start_node_id, "depth": bounded_depth,
            "nodes": list(nodes.values()), "edges": list(edges.values()),
            "truncated": truncated, "traversal": "undirected"}


def find_knowledge_path(start_node_id, target_node_id, max_depth=5):
    bounded_depth = max(1, min(int(max_depth), 10))
    with connect() as db:
        rows = _execute(db, """SELECT node_id, node_type, label, external_ref, metadata_json, created_at
            FROM knowledge_nodes WHERE node_id IN (?, ?)""",
            (start_node_id, target_node_id)).fetchall()
        known = {row["node_id"]: row for row in rows}
        if start_node_id not in known or target_node_id not in known:
            return None
        if start_node_id == target_node_id:
            row = known[start_node_id]
            node = dict(row)
            node["metadata"] = json.loads(node.pop("metadata_json"))
            return {"found": True, "path_length": 0, "nodes": [node], "edges": []}
        frontier = [start_node_id]
        visited = {start_node_id}
        parent = {}
        found = False
        for _ in range(bounded_depth):
            next_frontier = []
            for current in frontier:
                adjacent = _execute(db, """SELECT e.edge_id, e.source_node_id, e.target_node_id,
                    e.relation_type, e.metadata_json, e.created_at,
                    n.node_id AS neighbor_id, n.node_type AS neighbor_type,
                    n.label AS neighbor_label, n.external_ref AS neighbor_external_ref,
                    n.metadata_json AS neighbor_metadata_json, n.created_at AS neighbor_created_at
                    FROM knowledge_edges e
                    JOIN knowledge_nodes n ON n.node_id = CASE
                        WHEN e.source_node_id = ? THEN e.target_node_id ELSE e.source_node_id END
                    WHERE e.source_node_id = ? OR e.target_node_id = ?
                    ORDER BY e.edge_id""", (current, current, current)).fetchall()
                for edge in adjacent:
                    neighbor = edge["neighbor_id"]
                    if neighbor in visited:
                        continue
                    visited.add(neighbor)
                    parent[neighbor] = (current, dict(edge))
                    if neighbor not in known:
                        known[neighbor] = {
                            "node_id": neighbor, "node_type": edge["neighbor_type"],
                            "label": edge["neighbor_label"], "external_ref": edge["neighbor_external_ref"],
                            "metadata_json": edge["neighbor_metadata_json"],
                            "created_at": edge["neighbor_created_at"],
                        }
                    if neighbor == target_node_id:
                        found = True
                        break
                    next_frontier.append(neighbor)
                if found:
                    break
            if found:
                break
            frontier = next_frontier
            if not frontier:
                break
    if not found:
        return {"found": False, "path_length": None, "nodes": [], "edges": []}
    node_ids = [target_node_id]
    path_edges = []
    cursor = target_node_id
    while cursor != start_node_id:
        previous, edge = parent[cursor]
        path_edges.append(edge)
        node_ids.append(previous)
        cursor = previous
    node_ids.reverse()
    path_edges.reverse()
    path_nodes = []
    for node_id in node_ids:
        node = dict(known[node_id])
        node["metadata"] = json.loads(node.pop("metadata_json"))
        path_nodes.append(node)
    clean_edges = []
    for edge in path_edges:
        edge["metadata"] = json.loads(edge.pop("metadata_json"))
        for key in ("neighbor_id", "neighbor_type", "neighbor_label", "neighbor_external_ref",
                    "neighbor_metadata_json", "neighbor_created_at"):
            edge.pop(key, None)
        clean_edges.append(edge)
    return {"found": True, "path_length": len(clean_edges),
            "nodes": path_nodes, "edges": clean_edges, "traversal": "undirected"}


def submit_knowledge_review_result(request_id, assigned_core, result):
    serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
    with connect() as db:
        request = _execute(db, "SELECT assigned_core, status FROM knowledge_review_requests WHERE request_id = ?", (request_id,)).fetchone()
        if request is None or request["assigned_core"] != assigned_core or request["status"] != "acknowledged":
            return None, "not_eligible"
        cursor = _execute(db, """INSERT INTO knowledge_review_results
            (request_id, assigned_core, result_json) VALUES (?, ?, ?)
            ON CONFLICT(request_id) DO NOTHING""", (request_id, assigned_core, serialized))
        created = cursor.rowcount > 0
        row = _execute(db, "SELECT request_id, assigned_core, result_json, submitted_at FROM knowledge_review_results WHERE request_id = ?", (request_id,)).fetchone()
    item = dict(row)
    item["result"] = json.loads(item.pop("result_json"))
    if not created and item["result"] != result:
        return item, "conflict"
    return item, "created" if created else "duplicate"


def list_knowledge_review_results(node_id):
    with connect() as db:
        rows = _execute(db, """SELECT r.request_id, r.node_id, r.assigned_core, r.review_role,
            r.status, x.result_json, x.submitted_at FROM knowledge_review_requests r
            JOIN knowledge_review_results x ON x.request_id = r.request_id
            WHERE r.node_id = ? ORDER BY r.assigned_core""", (node_id,)).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["result"] = json.loads(item.pop("result_json"))
        results.append(item)
    return results


def save_knowledge_review_synthesis(snapshot_id, node_id, source_fingerprint, result):
    serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
    result_fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    with connect() as db:
        cursor = _execute(db, """INSERT INTO knowledge_review_syntheses
            (snapshot_id, node_id, source_fingerprint, result_json, result_fingerprint, integrity_version)
            VALUES (?, ?, ?, ?, ?, 1) ON CONFLICT(node_id, source_fingerprint) DO NOTHING""",
            (snapshot_id, node_id, source_fingerprint, serialized, result_fingerprint))
        created = cursor.rowcount > 0
        row = _execute(db, """SELECT snapshot_id, node_id, source_fingerprint,
            result_json, result_fingerprint, integrity_version, created_at
            FROM knowledge_review_syntheses
            WHERE node_id = ? AND source_fingerprint = ?""",
            (node_id, source_fingerprint)).fetchone()
    item = dict(row)
    item["result"] = json.loads(item.pop("result_json"))
    return item, created


def list_knowledge_review_syntheses(node_id, limit=50):
    bounded = max(1, min(int(limit), 100))
    with connect() as db:
        rows = _execute(db, """SELECT snapshot_id, node_id, source_fingerprint,
            result_json, result_fingerprint, integrity_version, created_at
            FROM knowledge_review_syntheses
            WHERE node_id = ? ORDER BY created_at DESC, snapshot_id DESC LIMIT ?""",
            (node_id, bounded)).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["result"] = json.loads(item.pop("result_json"))
        items.append(item)
    return items


def save_evaluation_run(
    evaluation_id: str,
    core: str,
    evaluation_type: str,
    score: int,
    report: dict[str, Any],
) -> dict[str, Any]:
    """Persist a bounded evaluation report, never the submitted model output."""
    report_json = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    with connect() as db:
        _execute(
            db,
            """INSERT INTO evaluation_runs
               (evaluation_id, core, evaluation_type, score, report_json)
               VALUES (?, ?, ?, ?, ?)""",
            (evaluation_id, core, evaluation_type, score, report_json),
        )
        row = _execute(
            db,
            """SELECT evaluation_id, core, evaluation_type, score, report_json, created_at
               FROM evaluation_runs WHERE evaluation_id = ?""",
            (evaluation_id,),
        ).fetchone()
    return _evaluation_run_dict(row)


def _evaluation_run_dict(row: Any) -> dict[str, Any]:
    item = dict(row)
    item["report"] = json.loads(item.pop("report_json"))
    return item


def list_evaluation_runs(core: str, limit: int = 50) -> list[dict[str, Any]]:
    with connect() as db:
        rows = _execute(
            db,
            """SELECT evaluation_id, core, evaluation_type, score, report_json, created_at
               FROM evaluation_runs WHERE core = ?
               ORDER BY created_at DESC, evaluation_id DESC LIMIT ?""",
            (core, limit),
        ).fetchall()
    return [_evaluation_run_dict(row) for row in rows]


def get_evaluation_run(core: str, evaluation_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = _execute(
            db,
            """SELECT evaluation_id, core, evaluation_type, score, report_json, created_at
               FROM evaluation_runs WHERE core = ? AND evaluation_id = ?""",
            (core, evaluation_id),
        ).fetchone()
    return _evaluation_run_dict(row) if row is not None else None
