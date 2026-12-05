from datetime import datetime, timedelta, timezone

from backend.app.db.database import Database


def test_schema_and_lifecycle(tmp_path):
    db = Database(tmp_path / "tracora.sqlite3")
    session = db.create_session(session_id="s1", name="test", shell="bash")
    activity = db.create_activity(session_id="s1", seq=1, command="nmap", argv=["-sV"], phase="recon",
                                  classifier_rule="reconnaissance", classifier_confidence=.9)
    db.append_chunk(activity["id"], 1, "password=hidden")
    done = db.finish_activity(activity["id"], status="success", exit_code=0)
    db.close_session("s1")
    assert session["status"] == "active"
    assert done["status"] == "success"
    assert bytes(db.get_chunks(activity["id"])[0]["data"]) == b"password=hidden"
    assert {row["name"] for row in db.list_sessions()} == {"test"}


def test_retention_removes_old_data(tmp_path):
    db = Database(tmp_path / "tracora.sqlite3")
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    db.create_session(session_id="old", started_at=old)
    removed = db.cleanup()
    assert removed == 1
    assert db.get_session("old") is None


def test_manual_activity_persists_evidence_audit_and_non_conflicting_sequence(tmp_path):
    db = Database(tmp_path / "tracora.sqlite3")
    db.create_session(session_id="live", name="term-1", shell="bash")
    terminal = db.create_activity(session_id="live", seq=1, command="nmap", phase="recon")

    manual = db.create_manual_activity(
        command="nmap -sV 10.10.10.5", phase="testing", cwd="/workspace",
        output="password=secret", session_id="live",
    )
    next_terminal = db.create_activity(session_id="live", seq=2, command="whoami")
    second_manual = db.create_manual_activity(command="Analyst finding", phase="reporting", session_id="live")

    assert manual["session_id"] == "live"
    assert manual["seq"] < 0 and second_manual["seq"] < manual["seq"]
    assert len({manual["id"], terminal["id"], next_terminal["id"]}) == 3
    assert manual["status"] == "success"
    assert manual["exit_code"] == 0
    assert manual["duration_ms"] == 0
    assert manual["phase_source"] == "manual"
    assert manual["classifier_rule"] == "manual"
    assert manual["tool_name"] == "nmap"
    assert manual["cwd"] == "/workspace"
    assert bytes(db.get_chunks(manual["id"])[0]["data"]) == b"password=secret"
    assert db.get_chunks(second_manual["id"]) == []

    with db.connect() as connection:
        entries = connection.execute(
            "SELECT event,detail FROM audit_log WHERE event='activity.manual_created' ORDER BY id"
        ).fetchall()
    assert len(entries) == 2
    assert entries[0]["detail"] == f"{manual['id']}:live:testing"
    assert entries[1]["detail"] == f"{second_manual['id']}:live:reporting"


def test_manual_activity_reuses_dedicated_dashboard_session(tmp_path):
    db = Database(tmp_path / "tracora.sqlite3")
    first = db.create_manual_activity(command="first note", phase="reporting")
    second = db.create_manual_activity(command="second note", phase="reporting")

    assert first["session_id"] == second["session_id"] == "manual-dashboard"
    manual_session = db.get_session("manual-dashboard")
    assert manual_session["name"] == "Manual / Dashboard"
    assert manual_session["status"] == "active"
    assert len(db.list_activities("manual-dashboard")) == 2


def test_delete_activity_cascades_output_and_audits(tmp_path):
    db = Database(tmp_path / "tracora.sqlite3")
    db.create_session(session_id="delete-session")
    activity = db.create_activity(session_id="delete-session", seq=1, command="echo evidence")
    db.append_chunk(activity["id"], 1, "saved evidence")

    assert db.delete_activity(activity["id"]) is True
    assert db.get_activity(activity["id"]) is None
    assert db.get_chunks(activity["id"]) == []
    assert db.delete_activity(activity["id"]) is False
    with db.connect() as connection:
        audit = connection.execute("SELECT event,detail FROM audit_log").fetchall()
    assert [(row["event"], row["detail"]) for row in audit] == [("activity.deleted", str(activity["id"]))]


def test_activity_ingestion_source_defaults_and_history_import_deduplicates(tmp_path):
    db = Database(tmp_path / "tracora.sqlite3")
    db.create_session(session_id="live-session")
    live = db.create_activity(session_id="live-session", seq=1, command="nmap")
    imported = db.create_history_activity(
        session_id="history-bash", command="nmap -sV", source="bash_history",
        ingestion_key="stable-history-key", phase="recon", classifier_rule="reconnaissance",
        classifier_confidence=0.9, tool_name="nmap", started_at="2025-01-01T00:00:00+00:00",
    )
    duplicate = db.create_history_activity(
        session_id="history-bash", command="nmap -sV", source="bash_history",
        ingestion_key="stable-history-key", phase="recon", classifier_rule="reconnaissance",
        classifier_confidence=0.9, tool_name="nmap",
    )

    assert live["ingestion_source"] == "live"
    assert imported["ingestion_source"] == "bash_history"
    assert duplicate is None
    assert len(db.list_activities()) == 2


def test_existing_activities_table_migrates_ingestion_source(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE sessions(id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', shell TEXT NOT NULL DEFAULT '',
          tty TEXT NOT NULL DEFAULT '', pid INTEGER, hostname TEXT NOT NULL DEFAULT '', started_at TEXT NOT NULL,
          ended_at TEXT, status TEXT NOT NULL DEFAULT 'active');
        CREATE TABLE activities(
          id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
          seq INTEGER NOT NULL, command TEXT NOT NULL, argv_json TEXT NOT NULL DEFAULT '[]', cwd TEXT NOT NULL DEFAULT '',
          started_at TEXT NOT NULL, ended_at TEXT, duration_ms INTEGER,
          status TEXT NOT NULL CHECK(status IN ('running','success','failed','interrupted')),
          exit_code INTEGER, interactive INTEGER NOT NULL DEFAULT 0, truncated INTEGER NOT NULL DEFAULT 0,
          tool_name TEXT, phase TEXT NOT NULL DEFAULT 'uncategorized', phase_source TEXT NOT NULL DEFAULT 'auto',
          classifier_rule TEXT, classifier_confidence REAL NOT NULL DEFAULT 0, UNIQUE(session_id,seq));
        INSERT INTO sessions(id,started_at) VALUES('old-session','2025-01-01T00:00:00+00:00');
        INSERT INTO activities(session_id,seq,command,started_at,status)
          VALUES('old-session',1,'echo old','2025-01-01T00:00:00+00:00','success');
    """)
    connection.close()

    db = Database(path)
    activity = db.get_activity(1)
    assert activity["ingestion_source"] == "live"
