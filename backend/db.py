"""Database layer for persisted Master Sheet sessions.

Production uses Turso (remote libSQL) when TURSO_DATABASE_URL is set.
Local development and tests fall back to a plain SQLite file.
"""
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

_schema_ready = False
_schema_lock = threading.Lock()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS master_sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def _connect():
    url = (os.environ.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.environ.get("TURSO_AUTH_TOKEN") or "").strip()
    if url:
        import libsql

        return libsql.connect(database=url, auth_token=token), "turso"
    path = os.environ.get("DATABASE_PATH") or "regisai.db"
    return sqlite3.connect(path), "sqlite"


def _close(conn):
    try:
        conn.close()
    except Exception:
        pass


def _ensure_schema(conn):
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        conn.execute(SCHEMA_SQL)
        conn.commit()
        _schema_ready = True


def backend_name():
    url = (os.environ.get("TURSO_DATABASE_URL") or "").strip()
    return "turso" if url else "sqlite"


def save_master_session(session):
    session_id = session["id"]
    title = str(session.get("title") or "Attendance")[:200]
    payload = json.dumps(session, separators=(",", ":"), ensure_ascii=False)
    now = datetime.now(timezone.utc).isoformat()
    created_at = session.get("createdAt") or now

    conn, _ = _connect()
    try:
        _ensure_schema(conn)
        conn.execute(
            """
            INSERT INTO master_sessions (id, title, payload, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                payload = excluded.payload,
                updated_at = excluded.updated_at
            """,
            (session_id, title, payload, created_at, now),
        )
        conn.commit()
    finally:
        _close(conn)
    return now


def load_master_session(session_id):
    conn, _ = _connect()
    try:
        _ensure_schema(conn)
        row = conn.execute(
            "SELECT payload, updated_at FROM master_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if not row:
            return None
        session = json.loads(row[0])
        if isinstance(session, dict):
            session["updatedAt"] = row[1]
        return session
    finally:
        _close(conn)


def delete_master_session(session_id):
    conn, _ = _connect()
    try:
        _ensure_schema(conn)
        conn.execute("DELETE FROM master_sessions WHERE id = ?", (session_id,))
        conn.commit()
    finally:
        _close(conn)
