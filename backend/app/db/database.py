from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.initialize()
        if self.path.exists():
            os.chmod(self.path, 0o600)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        return conn

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', shell TEXT NOT NULL DEFAULT '',
                    tty TEXT NOT NULL DEFAULT '', pid INTEGER, hostname TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL, ended_at TEXT, status TEXT NOT NULL DEFAULT 'active'
                );
                CREATE TABLE IF NOT EXISTS activities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    seq INTEGER NOT NULL, command TEXT NOT NULL, argv_json TEXT NOT NULL DEFAULT '[]', cwd TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL, ended_at TEXT, duration_ms INTEGER,
                    status TEXT NOT NULL CHECK(status IN ('running','success','failed','interrupted')),
                    exit_code INTEGER, interactive INTEGER NOT NULL DEFAULT 0, truncated INTEGER NOT NULL DEFAULT 0,
                    tool_name TEXT, phase TEXT NOT NULL DEFAULT 'uncategorized' CHECK(phase IN ('recon','testing','reporting','uncategorized')),
                    phase_source TEXT NOT NULL DEFAULT 'auto' CHECK(phase_source IN ('auto','manual')),
                    classifier_rule TEXT, classifier_confidence REAL NOT NULL DEFAULT 0,
                    UNIQUE(session_id, seq)
                );
                CREATE TABLE IF NOT EXISTS output_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
                    seq INTEGER NOT NULL, data BLOB NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(activity_id, seq)
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_activities_session ON activities(session_id, seq);
                CREATE INDEX IF NOT EXISTS idx_chunks_activity ON output_chunks(activity_id, seq);
                CREATE INDEX IF NOT EXISTS idx_sessions_started ON sessions(started_at);
                """
            )

    @staticmethod
    def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row else None

    def create_session(self, *, session_id: str, name: str = "", shell: str = "", tty: str = "", pid: int | None = None,
                       hostname: str = "", started_at: str | None = None) -> dict[str, Any]:
        with self.connect() as conn:
            conn.execute("""INSERT INTO sessions(id,name,shell,tty,pid,hostname,started_at,status)
                VALUES(?,?,?,?,?,?,?,'active') ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                shell=excluded.shell,tty=excluded.tty,pid=excluded.pid,hostname=excluded.hostname""",
                (session_id, name, shell, tty, pid, hostname, started_at or utcnow()))
            return self._dict(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()) or {}

    def close_session(self, session_id: str, ended_at: str | None = None) -> dict[str, Any] | None:
        with self.connect() as conn:
            conn.execute("UPDATE sessions SET ended_at=?,status='closed' WHERE id=?", (ended_at or utcnow(), session_id))
            return self._dict(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            return self._dict(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())

    def list_sessions(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?", (limit,))]

    def create_activity(self, *, session_id: str, seq: int, command: str, argv: list[str] | None = None,
                        cwd: str = "", interactive: bool = False, truncated: bool = False,
                        phase: str = "uncategorized", classifier_rule: str | None = None,
                        classifier_confidence: float = 0, tool_name: str | None = None,
                        phase_source: str = "auto",
                        started_at: str | None = None) -> dict[str, Any]:
        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM activities WHERE session_id=? AND seq=?", (session_id, seq)).fetchone()
            if existing:
                return self._dict(existing) or {}
            cursor = conn.execute(
                """INSERT INTO activities(session_id,seq,command,argv_json,cwd,started_at,status,interactive,truncated,
                   phase,phase_source,classifier_rule,classifier_confidence,tool_name)
                   VALUES(?,?,?,?,?,?,'running',?,? ,?,?,?,?,?)""",
                (session_id, seq, command, json.dumps(argv or []), cwd, started_at or utcnow(), int(interactive),
                 int(truncated), phase, phase_source, classifier_rule, classifier_confidence, tool_name),
            )
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (cursor.lastrowid,)).fetchone()) or {}

    def finish_activity(self, activity_id: int, *, status: str, exit_code: int | None = None,
                        ended_at: str | None = None, duration_ms: int | None = None) -> dict[str, Any] | None:
        if status not in {"success", "failed", "interrupted"}:
            raise ValueError("invalid final activity status")
        with self.connect() as conn:
            conn.execute("UPDATE activities SET status=?,exit_code=?,ended_at=?,duration_ms=? WHERE id=?",
                         (status, exit_code, ended_at or utcnow(), duration_ms, activity_id))
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (activity_id,)).fetchone())

    def append_chunk(self, activity_id: int, seq: int, data: bytes | str, created_at: str | None = None) -> dict[str, Any]:
        raw = data.encode("utf-8") if isinstance(data, str) else data
        if len(raw) > 64 * 1024:
            raise ValueError("output chunk exceeds 64 KiB")
        with self.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO output_chunks(activity_id,seq,data,created_at) VALUES(?,?,?,?)",
                                  (activity_id, seq, sqlite3.Binary(raw), created_at or utcnow()))
            return self._dict(conn.execute("SELECT id,activity_id,seq,created_at FROM output_chunks WHERE activity_id=? AND seq=?",
                                           (activity_id, seq)).fetchone()) or {}

    def set_activity_interactive(self, activity_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            conn.execute("UPDATE activities SET interactive=1 WHERE id=?", (activity_id,))
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (activity_id,)).fetchone())

    def list_activities(self, session_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if session_id:
                rows = conn.execute("SELECT * FROM activities WHERE session_id=? ORDER BY seq DESC LIMIT ?", (session_id, limit))
            else:
                rows = conn.execute("SELECT * FROM activities ORDER BY started_at DESC LIMIT ?", (limit,))
            return [dict(row) for row in rows]

    def get_activity(self, activity_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (activity_id,)).fetchone())

    def get_activity_by_sequence(self, session_id: str, seq: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            return self._dict(conn.execute(
                "SELECT * FROM activities WHERE session_id=? AND seq=?", (session_id, seq)).fetchone())

    def get_chunks(self, activity_id: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT id,activity_id,seq,data,created_at FROM output_chunks WHERE activity_id=? ORDER BY seq", (activity_id,))]

    def reassign_phase(self, activity_id: int, phase: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            conn.execute("UPDATE activities SET phase=?,phase_source='manual' WHERE id=?", (phase, activity_id))
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (activity_id,)).fetchone())

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (key, value))

    def audit(self, event: str, detail: str = "", ts: str | None = None) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO audit_log(ts,event,detail) VALUES(?,?,?)", (ts or utcnow(), event, detail))

    def cleanup(self, days: int = 30, now: datetime | None = None) -> int:
        cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat()
        with self.connect() as conn:
            old = [row[0] for row in conn.execute("SELECT id FROM sessions WHERE COALESCE(ended_at,started_at) < ?", (cutoff,))]
            conn.executemany("DELETE FROM sessions WHERE id=?", [(sid,) for sid in old])
            conn.execute("DELETE FROM output_chunks WHERE created_at < ?", (cutoff,))
            conn.execute("DELETE FROM audit_log WHERE ts < ?", (cutoff,))
            return len(old)
