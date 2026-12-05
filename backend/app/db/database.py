from __future__ import annotations

import json
import os
import shlex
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
                    ingestion_source TEXT NOT NULL DEFAULT 'live', source TEXT NOT NULL DEFAULT 'live', ingestion_key TEXT UNIQUE,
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
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(activities)")}
            if "ingestion_source" not in columns:
                conn.execute("ALTER TABLE activities ADD COLUMN ingestion_source TEXT NOT NULL DEFAULT 'live'")
            if "source" not in columns:
                conn.execute("ALTER TABLE activities ADD COLUMN source TEXT NOT NULL DEFAULT 'live'")
            if "ingestion_key" not in columns:
                conn.execute("ALTER TABLE activities ADD COLUMN ingestion_key TEXT")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_activities_ingestion_key ON activities(ingestion_key) WHERE ingestion_key IS NOT NULL")

    @staticmethod
    def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        result = dict(row)
        if "ingestion_source" in result:
            result.setdefault("source", result["ingestion_source"])
        return result

    @classmethod
    def _activity_dicts(cls, rows) -> list[dict[str, Any]]:
        return [cls._dict(row) or {} for row in rows]

    def create_session(self, *, session_id: str, name: str = "", shell: str = "", tty: str = "", pid: int | None = None,
                       hostname: str = "", started_at: str | None = None) -> dict[str, Any]:
        with self.connect() as conn:
            conn.execute("""INSERT INTO sessions(id,name,shell,tty,pid,hostname,started_at,status)
                VALUES(?,?,?,?,?,?,?,'active') ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                shell=excluded.shell,tty=excluded.tty,pid=excluded.pid,hostname=excluded.hostname""",
                (session_id, name, shell, tty, pid, hostname, started_at or utcnow()))
            return self._dict(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()) or {}

    def ensure_session(self, session_id: str, *, name: str = "", shell: str = "bash", tty: str = "pts/0",
                       pid: int | None = None, hostname: str = "local",
                       started_at: str | None = None) -> tuple[dict[str, Any], bool]:
        """Return a session row, recreating it when a reset removed it.

        The boolean indicates whether this call inserted the session. Defaults
        make it safe to recover command events that arrive without session
        metadata after a workspace reset.
        """
        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            if existing:
                return self._dict(existing) or {}, False
            cursor = conn.execute(
                """INSERT OR IGNORE INTO sessions(id,name,shell,tty,pid,hostname,started_at,status)
                   VALUES(?,?,?,?,?,?,?,'active')""",
                (session_id, name or session_id, shell or "bash", tty or "pts/0", pid,
                 hostname or "local", started_at or utcnow()),
            )
            session = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            return self._dict(session) or {}, cursor.rowcount > 0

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
                        ingestion_source: str = "live",
                        started_at: str | None = None) -> dict[str, Any]:
        if ingestion_source not in {"live", "spool", "bash_history", "zsh_history"}:
            raise ValueError("invalid ingestion source")
        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM activities WHERE session_id=? AND seq=?", (session_id, seq)).fetchone()
            if existing:
                return self._dict(existing) or {}
            cursor = conn.execute(
                """INSERT INTO activities(session_id,seq,command,argv_json,cwd,started_at,status,interactive,truncated,
                   phase,phase_source,classifier_rule,classifier_confidence,tool_name,ingestion_source,source)
                   VALUES(?,?,?,?,?,?,'running',?,? ,?,?,?,?,?,?,?)""",
                (session_id, seq, command, json.dumps(argv or []), cwd, started_at or utcnow(), int(interactive),
                 int(truncated), phase, phase_source, classifier_rule, classifier_confidence, tool_name, ingestion_source,
                 ingestion_source),
            )
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (cursor.lastrowid,)).fetchone()) or {}

    def create_manual_activity(self, *, command: str, phase: str, cwd: str = "dashboard",
                               output: str | None = None, session_id: str | None = None) -> dict[str, Any]:
        """Create a completed, manually entered activity and optional evidence atomically."""
        timestamp = utcnow()
        resolved_session_id = session_id or "manual-dashboard"
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if session_id is None:
                conn.execute(
                    """INSERT INTO sessions(id,name,shell,tty,hostname,started_at,status)
                       VALUES(?,'Manual / Dashboard','dashboard','','',?,'active')
                       ON CONFLICT(id) DO UPDATE SET name=excluded.name,shell=excluded.shell,
                       ended_at=NULL,status='active'""",
                    (resolved_session_id, timestamp),
                )
            try:
                tokens = shlex.split(command)
            except ValueError:
                tokens = command.split(maxsplit=1)
            tool_name = Path(tokens[0]).name if tokens and Path(tokens[0]).name else "manual"
            if conn.execute("SELECT 1 FROM sessions WHERE id=?", (resolved_session_id,)).fetchone() is None:
                raise ValueError(f"unknown session: {resolved_session_id}")
            # Agent-generated sequence numbers are nonnegative and owned by the
            # terminal agent. Negative numbers keep manual entries unique without
            # racing or consuming the next sequence that agent will emit.
            minimum = conn.execute(
                "SELECT MIN(seq) FROM activities WHERE session_id=?", (resolved_session_id,)
            ).fetchone()[0]
            seq = min(0, minimum if minimum is not None else 0) - 1
            cursor = conn.execute(
                """INSERT INTO activities(session_id,seq,command,argv_json,cwd,started_at,ended_at,
                   duration_ms,status,exit_code,interactive,truncated,tool_name,phase,phase_source,
                   classifier_rule,classifier_confidence)
                   VALUES(?,?,?,'[]',?,?,?,0,'success',0,0,0,?,?, 'manual','manual',1.0)""",
                (resolved_session_id, seq, command, cwd, timestamp, timestamp, tool_name, phase),
            )
            activity_id = cursor.lastrowid
            if output is not None:
                conn.execute(
                    "INSERT INTO output_chunks(activity_id,seq,data,created_at) VALUES(?,1,?,?)",
                    (activity_id, sqlite3.Binary(output.encode("utf-8")), timestamp),
                )
            conn.execute(
                "INSERT INTO audit_log(ts,event,detail) VALUES(?,?,?)",
                (timestamp, "activity.manual_created", f"{activity_id}:{resolved_session_id}:{phase}"),
            )
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (activity_id,)).fetchone()) or {}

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
                rows = conn.execute("SELECT * FROM activities WHERE session_id=? ORDER BY started_at DESC,seq DESC LIMIT ?", (session_id, limit))
            else:
                rows = conn.execute("SELECT * FROM activities ORDER BY started_at DESC LIMIT ?", (limit,))
            return self._activity_dicts(rows)

    def get_activity(self, activity_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (activity_id,)).fetchone())

    def delete_activity(self, activity_id: int | str) -> bool:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute("DELETE FROM activities WHERE id=?", (activity_id,))
            if cursor.rowcount == 0:
                return False
            conn.execute("INSERT INTO audit_log(ts,event,detail) VALUES(?,?,?)",
                         (utcnow(), "activity.deleted", str(activity_id)))
            return True

    def create_history_activity(self, *, session_id: str, command: str, source: str,
                                ingestion_key: str, phase: str, classifier_rule: str | None,
                                classifier_confidence: float, tool_name: str | None,
                                started_at: str | None = None) -> dict[str, Any] | None:
        if source not in {"bash_history", "zsh_history"}:
            raise ValueError("invalid history ingestion source")
        timestamp = started_at or utcnow()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT INTO sessions(id,name,shell,tty,hostname,started_at,status)
                   VALUES(?,?,?,'','',?,'active') ON CONFLICT(id) DO NOTHING""",
                (session_id, f"{source.replace('_history', '').title()} History", source.replace("_history", ""), timestamp),
            )
            if conn.execute("SELECT 1 FROM activities WHERE ingestion_key=?", (ingestion_key,)).fetchone():
                return None
            minimum = conn.execute("SELECT MIN(seq) FROM activities WHERE session_id=?", (session_id,)).fetchone()[0]
            seq = min(0, minimum if minimum is not None else 0) - 1
            cursor = conn.execute(
                """INSERT OR IGNORE INTO activities(session_id,seq,command,argv_json,cwd,started_at,ended_at,
                   duration_ms,status,exit_code,interactive,truncated,tool_name,phase,phase_source,
                   classifier_rule,classifier_confidence,ingestion_source,source,ingestion_key)
                   VALUES(?,?,?,'[]','',?,?,0,'success',NULL,0,0,?,?,'auto',?,?,?,?,?)""",
                (session_id, seq, command, timestamp, timestamp, tool_name, phase, classifier_rule,
                 classifier_confidence, source, source, ingestion_key),
            )
            if cursor.rowcount == 0:
                return None
            return self._dict(conn.execute("SELECT * FROM activities WHERE id=?", (cursor.lastrowid,)).fetchone())

    def get_workspace_settings(self) -> dict[str, Any]:
        from ..models import DEFAULT_RECOVERY_SETTINGS

        settings = dict(DEFAULT_RECOVERY_SETTINGS)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT key,value FROM settings WHERE key IN ('recovery_mode','history_import_sources','history_import_scope','history_import_limit')"
            ).fetchall()
        for row in rows:
            key, value = row["key"], row["value"]
            try:
                settings[key] = json.loads(value) if key in {"history_import_sources", "history_import_limit"} else value
            except (json.JSONDecodeError, TypeError):
                continue
        return settings

    def set_workspace_settings(self, settings: dict[str, Any]) -> None:
        timestamp = utcnow()
        values = {
            "recovery_mode": settings["recovery_mode"],
            "history_import_sources": json.dumps(settings["history_import_sources"]),
            "history_import_scope": settings["history_import_scope"],
            "history_import_limit": json.dumps(settings["history_import_limit"]),
        }
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany(
                "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                values.items(),
            )
            conn.execute("INSERT INTO audit_log(ts,event,detail) VALUES(?,?,?)",
                         (timestamp, "workspace.recovery_settings_updated", settings["recovery_mode"]))

    def reset_workspace(self) -> dict[str, int]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            activities = conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
            conn.execute("DELETE FROM sessions")
            conn.execute("INSERT INTO audit_log(ts,event,detail) VALUES(?,?,?)",
                         (utcnow(), "workspace.reset", f"sessions={sessions};activities={activities}"))
            return {"sessions_deleted": sessions, "activities_deleted": activities}

    def reclassify_uncategorized(self, classifier) -> list[dict[str, Any]]:
        """Apply classifier rules to eligible uncategorized activities and return changes."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                """SELECT id,command,argv_json FROM activities
                   WHERE phase='uncategorized' AND phase_source!='manual' ORDER BY id"""
            ).fetchall()
            changed_ids = []
            for row in rows:
                try:
                    argv = json.loads(row["argv_json"])
                except (json.JSONDecodeError, TypeError):
                    argv = []
                if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
                    argv = []
                result = classifier.classify(row["command"], argv)
                if result.phase == "uncategorized":
                    continue
                conn.execute(
                    """UPDATE activities SET phase=?,classifier_rule=?,classifier_confidence=?,tool_name=?
                       WHERE id=? AND phase='uncategorized' AND phase_source!='manual'""",
                    (result.phase, result.rule, result.confidence, result.tool_name, row["id"]),
                )
                if conn.execute("SELECT changes()").fetchone()[0]:
                    changed_ids.append(row["id"])
            if not changed_ids:
                return []
            placeholders = ",".join("?" for _ in changed_ids)
            return self._activity_dicts(conn.execute(
                f"SELECT * FROM activities WHERE id IN ({placeholders}) ORDER BY id", changed_ids
            ))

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
