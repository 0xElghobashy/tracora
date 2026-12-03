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
