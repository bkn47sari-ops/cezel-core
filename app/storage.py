import os
import sqlite3
from pathlib import Path
from typing import Any

DB_PATH = os.getenv("CEZEL_DB_PATH", "cezel.db")


def connect() -> sqlite3.Connection:
    path = Path(DB_PATH)
    if str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize() -> None:
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                core TEXT NOT NULL,
                memory_key TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(core, memory_key)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS evolution_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                core TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TEXT
            )
        """)


def list_memories(core: str) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            "SELECT memory_key, content, created_at, updated_at FROM memories WHERE core = ? ORDER BY updated_at DESC",
            (core,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_memory(core: str, memory_key: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            "SELECT memory_key, content, created_at, updated_at FROM memories WHERE core = ? AND memory_key = ?",
            (core, memory_key),
        ).fetchone()
    return dict(row) if row else None


def save_memory(core: str, memory_key: str, content: str) -> dict[str, Any]:
    with connect() as db:
        db.execute("""
            INSERT INTO memories (core, memory_key, content)
            VALUES (?, ?, ?)
            ON CONFLICT(core, memory_key) DO UPDATE SET
                content = excluded.content,
                updated_at = CURRENT_TIMESTAMP
        """, (core, memory_key, content))
    result = get_memory(core, memory_key)
    assert result is not None
    return result


def delete_memory(core: str, memory_key: str) -> bool:
    with connect() as db:
        cursor = db.execute(
            "DELETE FROM memories WHERE core = ? AND memory_key = ?",
            (core, memory_key),
        )
    return cursor.rowcount > 0


def create_proposal(core: str, title: str, description: str) -> dict[str, Any]:
    with connect() as db:
        cursor = db.execute(
            "INSERT INTO evolution_proposals (core, title, description) VALUES (?, ?, ?)",
            (core, title, description),
        )
        proposal_id = cursor.lastrowid
        row = db.execute(
            "SELECT id, core, title, description, status, created_at FROM evolution_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()
    return dict(row)


def list_proposals(status: str | None = None) -> list[dict[str, Any]]:
    with connect() as db:
        if status:
            rows = db.execute(
                "SELECT id, core, title, description, status, created_at, reviewed_at FROM evolution_proposals WHERE status = ? ORDER BY id DESC",
                (status,),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT id, core, title, description, status, created_at, reviewed_at FROM evolution_proposals ORDER BY id DESC"
            ).fetchall()
    return [dict(row) for row in rows]


def review_proposal(proposal_id: int, decision: str) -> dict[str, Any] | None:
    with connect() as db:
        cursor = db.execute(
            "UPDATE evolution_proposals SET status = ?, reviewed_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending'",
            (decision, proposal_id),
        )
        if cursor.rowcount == 0:
            return None
        row = db.execute(
            "SELECT id, core, title, description, status, created_at, reviewed_at FROM evolution_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()
    return dict(row)
