from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app.auth import TokenStore
from backend.app.classifier.engine import Classifier
from backend.app.db.database import Database
from backend.app.main import create_app
from backend.app.recovery import RecoveryService
from tracora_agent.models import envelope
from tracora_agent.spool import Spool as AgentSpool


class CaptureHub:
    def __init__(self):
        self.events = []

    async def broadcast(self, event):
        self.events.append(event)


def service(tmp_path):
    return RecoveryService(
        Database(tmp_path / "db.sqlite3"), Classifier(), CaptureHub(),
        tmp_path / "agent-spool.jsonl", home=tmp_path / "home",
    )


def write_spool(path, *records):
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")


def test_history_parsers_support_bash_timestamps_and_zsh_extended_format():
    bash = RecoveryService.parse_bash_history("#1700000000\nnmap -sV\necho plain\n")
    zsh = RecoveryService.parse_zsh_history(": 1700000000:2;whoami\nplain command\n")

    assert bash == [
        {"command": "nmap -sV", "timestamp": "1700000000", "line": 2},
        {"command": "echo plain", "timestamp": None, "line": 3},
    ]
    assert zsh == [
        {"command": "whoami", "timestamp": "1700000000", "line": 1},
        {"command": "plain command", "timestamp": None, "line": 2},
    ]


def test_history_sync_is_scoped_classified_broadcast_and_idempotent(tmp_path):
    recovery = service(tmp_path)
    recovery.home.mkdir()
    (recovery.home / ".bash_history").write_text("one\ntwo\nnmap -sV target\n", encoding="utf-8")
    recovery.db.set_workspace_settings({
        "recovery_mode": "recover_all", "history_import_sources": ["bash"],
        "history_import_scope": "count", "history_import_limit": 2,
    })

    first = asyncio.run(recovery.sync())
    second = asyncio.run(recovery.sync())
    activities = recovery.db.list_activities()

    assert first["imported"] == {"bash": 2, "zsh": 0}
    assert second["imported"] == {"bash": 0, "zsh": 0}
    assert [row["command"] for row in activities] == ["nmap -sV target", "two"]
    assert all(row["ingestion_source"] == "bash_history" for row in activities)
    assert any(event["type"] == "activity.created" for event in recovery.hub.events)


def test_recover_all_replays_spool_and_persists_spool_source(tmp_path):
    recovery = service(tmp_path)
    timestamp = datetime.now(timezone.utc).isoformat()
    write_spool(
        recovery.spool_path,
        envelope("session.open", {"session_id": "offline", "shell": "bash"}, "open"),
        envelope("command.start", {"session_id": "offline", "seq": 1, "command": "nmap", "argv": []}, "start"),
        envelope("output.chunk", {
            "session_id": "offline", "command_seq": 1, "seq": 1, "data": "recovered output",
        }, "output"),
        envelope("command.end", {"session_id": "offline", "seq": 1, "exit_code": 0}, "end"),
    )

    result = asyncio.run(recovery.apply_startup_policy())
    activity = recovery.db.list_activities("offline")[0]

    assert result["spool_recovered"] == 4
    assert activity["ingestion_source"] == "spool"
    assert activity["status"] == "success"
    assert recovery.db.get_chunks(activity["id"])[0]["data"] == b"recovered output"
    assert recovery.pending_spool_count() == 0


def test_replay_recreates_session_for_spooled_command_without_session_open(tmp_path):
    recovery = service(tmp_path)
    started_at = datetime.now(timezone.utc).isoformat()
    write_spool(recovery.spool_path, envelope("command.start", {
        "session_id": "cleared-session", "seq": 4, "command": "nmap -sV", "argv": ["nmap", "-sV"],
        "shell": "zsh", "tty": "/dev/pts/4", "hostname": "workstation", "started_at": started_at,
    }, "command-start"))

    assert asyncio.run(recovery.replay_spool()) == 1

    session = recovery.db.get_session("cleared-session")
    activity = recovery.db.list_activities("cleared-session")[0]
    assert session["shell"] == "zsh"
    assert session["tty"] == "/dev/pts/4"
    assert session["hostname"] == "workstation"
    assert session["status"] == "active"
    assert activity["command"] == "nmap -sV"
    assert recovery.pending_spool_count() == 0


def test_live_agent_recreates_session_after_start_fresh_workspace_reset(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    session_id = "still-connected-session"
    with TestClient(app) as client:
        with client.websocket_connect(
            f"/ws/dashboard?token={app.state.tokens.dashboard_token}",
            headers={"origin": "http://127.0.0.1:5173"},
        ) as dashboard:
            with client.websocket_connect(f"/ws/agent?token={app.state.tokens.agent_token}") as agent:
                agent.send_json(envelope("hello", {}, "hello"))
                assert agent.receive_json()["type"] == "hello.ack"
                assert agent.receive_json()["type"] == "config.update"

                agent.send_json(envelope("session.open", {
                    "session_id": session_id, "name": "term-7", "shell": "zsh",
                    "tty": "/dev/pts/7", "hostname": "workstation",
                }, "session-open"))
                assert agent.receive_json()["type"] == "ack"
                assert dashboard.receive_json()["type"] == "session.updated"

                app.state.db.set_workspace_settings({
                    "recovery_mode": "new_only_clear_db", "history_import_sources": [],
                    "history_import_scope": "all", "history_import_limit": 50,
                })
                reset = client.post("/api/recovery/sync")
                assert reset.status_code == 200
                assert reset.json()["workspace_reset"] is not None
                assert app.state.db.get_session(session_id) is None
                assert dashboard.receive_json()["type"] == "workspace.refresh"

                agent.send_json(envelope("command.start", {
                    "session_id": session_id, "seq": 1, "command": "whoami", "argv": ["whoami"],
                }, "command-start"))
                assert agent.receive_json()["type"] == "ack"
                recreated = dashboard.receive_json()
                created = dashboard.receive_json()

    assert recreated["type"] == "session.updated"
    assert recreated["payload"]["id"] == session_id
    assert recreated["payload"]["shell"] == "zsh"
    assert recreated["payload"]["tty"] == "/dev/pts/7"
    assert recreated["payload"]["hostname"] == "workstation"
    assert created["type"] == "activity.created"
    assert created["payload"]["session_id"] == session_id
    assert app.state.db.list_activities(session_id)[0]["command"] == "whoami"


@pytest.mark.parametrize(("message_type", "payload"), [
    ("session.close", {"session_id": "missing-session"}),
    ("command.interactive", {"session_id": "missing-session", "command_seq": 7}),
    ("command.interactive", {"session_id": "missing-session", "seq": 7}),
    ("output.chunk", {
        "session_id": "missing-session", "command_seq": 7, "seq": 1, "data": "orphan output",
    }),
    ("output", {"activity_id": 987654, "seq": 1, "data": "orphan output"}),
    ("command.end", {"session_id": "missing-session", "seq": 7, "exit_code": 0}),
    ("command.finished", {"activity_id": 987654, "seq": 7, "exit_code": 0}),
])
@pytest.mark.parametrize("during_startup", [False, True])
def test_orphaned_spool_events_are_warned_skipped_and_cleared(
    tmp_path, caplog, message_type, payload, during_startup,
):
    recovery = service(tmp_path)
    event = envelope(message_type, payload, f"orphan-{message_type}")
    recovery.spool_path.write_text(
        "malformed json line\n" + json.dumps(event) + "\n", encoding="utf-8",
    )

    if during_startup:
        app = create_app(recovery.db, TokenStore(tmp_path / "tokens"), recovery_service=recovery)
        with TestClient(app) as client:
            assert client.get("/health").json() == {"status": "ok"}
    else:
        assert asyncio.run(recovery.replay_spool()) == 1

    assert recovery.pending_spool_count() == 0
    assert recovery.spool_path.read_text(encoding="utf-8") == ""
    assert "orphaned spooled" in caplog.text
    assert recovery.db.list_sessions() == []
    assert recovery.db.list_activities() == []
    assert recovery.hub.events == []


@pytest.mark.parametrize("during_startup", [False, True])
def test_replay_drains_mixed_orphaned_and_valid_events_after_reset(tmp_path, caplog, during_startup):
    recovery = service(tmp_path)
    recovery.db.create_session(session_id="cleared-session")
    recovery.db.create_activity(session_id="cleared-session", seq=1, command="old command")
    recovery.db.reset_workspace()
    records = [
        envelope("output.chunk", {
            "session_id": "cleared-session", "command_seq": 1, "seq": 1, "data": "old output",
        }, "orphan-output"),
        envelope("session.close", {"session_id": "cleared-session"}, "orphan-close"),
        envelope("command.interactive", {
            "session_id": "cleared-session", "command_seq": 1,
        }, "orphan-interactive"),
        envelope("command.end", {
            "session_id": "cleared-session", "seq": 1, "exit_code": 0,
        }, "orphan-end"),
        envelope("command.start", {
            "session_id": "recovered-session", "seq": 2, "command": "nmap", "argv": ["nmap"],
        }, "valid-start"),
        envelope("command.interactive", {
            "session_id": "recovered-session", "command_seq": 2,
        }, "valid-interactive"),
        envelope("output.chunk", {
            "session_id": "recovered-session", "command_seq": 2, "seq": 1, "data": "valid output",
        }, "valid-output"),
        envelope("command.end", {
            "session_id": "recovered-session", "seq": 2, "exit_code": 0,
        }, "valid-end"),
        envelope("session.close", {"session_id": "recovered-session"}, "valid-close"),
    ]
    write_spool(recovery.spool_path, *records)

    if during_startup:
        app = create_app(recovery.db, TokenStore(tmp_path / "tokens"), recovery_service=recovery)
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
    else:
        assert asyncio.run(recovery.replay_spool()) == len(records)

    assert recovery.db.get_session("cleared-session") is None
    assert recovery.db.get_session("recovered-session")["status"] == "closed"
    activity, = recovery.db.list_activities()
    assert activity["command"] == "nmap"
    assert activity["interactive"] == 1
    assert activity["status"] == "success"
    assert activity["ingestion_source"] == "spool"
    assert recovery.db.get_chunks(activity["id"])[0]["data"] == b"valid output"
    assert "orphan-close" in caplog.text
    assert "orphan-interactive" in caplog.text
    assert recovery.spool_path.read_text(encoding="utf-8") == ""
    assert asyncio.run(recovery.replay_spool()) == 0


def test_replay_failure_clears_processed_events_and_preserves_pending_events(tmp_path, monkeypatch):
    recovery = service(tmp_path)
    completed = envelope("heartbeat", {}, "completed")
    orphan = envelope("session.close", {"session_id": "missing"}, "orphan")
    failing = envelope("command.start", {
        "session_id": "retry-session", "seq": 1, "command": "whoami",
    }, "retry-start")
    pending = envelope("command.end", {
        "session_id": "retry-session", "seq": 1, "exit_code": 0,
    }, "pending-end")
    newly_queued = envelope("heartbeat", {}, "newly-queued")
    write_spool(recovery.spool_path, completed, orphan, failing, pending)

    def fail_activity_write(**kwargs):
        AgentSpool(recovery.spool_path).append(newly_queued)
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as patch:
        patch.setattr(recovery.db, "create_activity", fail_activity_write)
        with pytest.raises(sqlite3.OperationalError, match="database is locked"):
            asyncio.run(recovery.replay_spool())

    assert recovery.spool.read() == [failing, pending, newly_queued]
    assert asyncio.run(recovery.replay_spool()) == 3
    assert recovery.db.list_activities("retry-session")[0]["status"] == "success"
    assert recovery.spool_path.read_text(encoding="utf-8") == ""


def test_replay_clears_corrupted_spool_without_valid_records(tmp_path):
    recovery = service(tmp_path)
    recovery.spool_path.write_text("not-json\n{}\n", encoding="utf-8")

    assert asyncio.run(recovery.replay_spool()) == 0

    assert recovery.pending_spool_count() == 0
    assert recovery.spool_path.read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("mode,expect_sessions,expect_pending", [
    ("new_only_keep_db", 1, 0),
    ("new_only_clear_db", 0, 0),
])
def test_new_only_policies_discard_spool(tmp_path, mode, expect_sessions, expect_pending):
    recovery = service(tmp_path)
    recovery.db.create_session(session_id="existing")
    write_spool(recovery.spool_path, envelope("heartbeat", {}, "heartbeat"))
    recovery.db.set_workspace_settings({
        "recovery_mode": mode, "history_import_sources": ["spool"],
        "history_import_scope": "count", "history_import_limit": 50,
    })

    asyncio.run(recovery.apply_startup_policy())

    assert len(recovery.db.list_sessions()) == expect_sessions
    assert recovery.pending_spool_count() == expect_pending


def test_recovery_settings_api_validates_and_preserves_redaction(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACORA_DATA_DIR", str(tmp_path / "data"))
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    with TestClient(app) as client:
        client.put("/api/settings/redaction_patterns", json={"value": json.dumps([r"token=\S+"])})
        response = client.put("/api/settings", json={
            "recovery_mode": "new_only_keep_db", "history_import_sources": ["bash"],
            "history_import_scope": "all", "history_import_limit": 3,
        })
        current = client.get("/api/settings")
        invalid = client.put("/api/settings", json={"history_import_limit": 0})

    assert response.status_code == 200
    assert current.json()["redaction_patterns"] == json.dumps([r"token=\S+"])
    assert current.json()["recovery_mode"] == "new_only_keep_db"
    assert current.json()["history_import_sources"] == ["bash"]
    assert current.json()["history_import_scope"] == "all"
    assert current.json()["history_import_limit"] == 3
    assert invalid.status_code == 422
