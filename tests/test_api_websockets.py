from datetime import datetime, timezone

import pytest

fastapi = pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.auth import TokenStore
from backend.app.db.database import Database
from backend.app.main import create_app


def msg(kind, payload, ident="1"):
    return {"v": 1, "type": kind, "id": ident, "ts": datetime.now(timezone.utc).isoformat(), "payload": payload}


def test_agent_and_dashboard_websockets(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        with client.websocket_connect(f"/ws/dashboard?token={app.state.tokens.dashboard_token}",
                                      headers={"origin": "http://127.0.0.1:5173"}) as dashboard:
            with client.websocket_connect(f"/ws/agent?token={app.state.tokens.agent_token}") as agent:
                agent.send_json(msg("hello", {}))
                assert agent.receive_json()["type"] == "hello.ack"
                assert agent.receive_json()["type"] == "config.update"
                agent.send_json(msg("session.open", {"session_id": "s1", "shell": "bash"}))
                assert agent.receive_json()["type"] == "ack"
                assert dashboard.receive_json()["type"] == "session.updated"
                agent.send_json(msg("command.start", {"session_id": "s1", "seq": 1, "command": "nmap", "argv": []}))
                assert agent.receive_json()["type"] == "ack"
                assert dashboard.receive_json()["type"] == "activity.created"
                activity = app.state.db.list_activities("s1")[0]
                agent.send_json(msg("output.chunk", {"session_id": "s1", "command_seq": 1, "seq": 1, "data": "password=secret"}))
                assert agent.receive_json()["type"] == "ack"
                dashboard_chunk = dashboard.receive_json()
                assert dashboard_chunk["type"] == "output.chunk"
                assert dashboard_chunk["payload"]["data"] == "password=[REDACTED]"
                assert bytes(app.state.db.get_chunks(activity["id"])[0]["data"]) == b"password=secret"
                api_chunks = client.get(f"/api/activities/{activity['id']}/output").json()
                assert api_chunks[0]["data"] == "password=[REDACTED]"
            dashboard.send_json(msg("activity.reassign_phase", {"activity_id": activity["id"], "phase": "reporting"}))
            assert dashboard.receive_json()["type"] == "activity.phase_changed"
        assert app.state.db.get_activity(activity["id"])["phase_source"] == "manual"


def test_invalid_tokens_and_origins(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as agent_error:
            with client.websocket_connect("/ws/agent?token=wrong"):
                pass
        assert agent_error.value.code == 4401

        with pytest.raises(WebSocketDisconnect) as dashboard_error:
            with client.websocket_connect(f"/ws/dashboard?token={app.state.tokens.dashboard_token}",
                                          headers={"origin": "http://localhost.evil"}):
                pass
        assert dashboard_error.value.code == 4403


def test_note_activity_output_returns_saved_redacted_note_text(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    session = app.state.db.create_session(session_id="notes", shell="bash")
    note = app.state.db.create_activity(
        session_id=session["id"], seq=1, command="tracora note",
        argv=["Finding details:", "password=hunter2"], phase="reporting",
        phase_source="manual", cwd="/tmp",
    )
    app.state.db.finish_activity(note["id"], status="success", exit_code=0, duration_ms=0)

    with TestClient(app) as client:
        response = client.get(f"/api/activities/{note['id']}/output")

    assert response.status_code == 200
    assert response.json() == [{
        "id": None,
        "activity_id": note["id"],
        "seq": 0,
        "created_at": note["started_at"],
        "data": "Finding details: password=[REDACTED]",
    }]
    # The note text lives on the activity, not in terminal output chunks.
    assert app.state.db.get_chunks(note["id"]) == []


@pytest.mark.parametrize("phase", ["recon", "testing", "reporting", "uncategorized"])
def test_create_manual_activity_for_each_phase(tmp_path, phase):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))

    with TestClient(app) as client:
        response = client.post("/api/activities", json={"command": "nmap -sV 10.10.10.5", "phase": phase})
        activities = client.get("/api/activities").json()

    assert response.status_code == 201
    activity = response.json()
    assert activity["id"] > 0
    assert activity["command"] == "nmap -sV 10.10.10.5"
    assert activity["phase"] == phase
    assert activity["phase_source"] == "manual"
    assert activity["status"] == "success"
    assert activity["exit_code"] == 0
    assert activity["duration_ms"] == 0
    assert activity["tool_name"] == "nmap"
    assert activity["session_id"] == "manual-dashboard"
    assert len([item for item in activities if item["id"] == activity["id"]]) == 1


@pytest.mark.parametrize("payload", [
    {"command": "", "phase": "recon"},
    {"command": "   ", "phase": "recon"},
    {"command": "nmap", "phase": "unknown"},
    {"command": "nmap", "phase": "recon", "unexpected": True},
    {"command": "nmap", "phase": "recon", "output": "é" * 32769},
])
def test_create_manual_activity_rejects_invalid_payloads(tmp_path, payload):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))

    with TestClient(app) as client:
        response = client.post("/api/activities", json=payload)

    assert response.status_code == 422


def test_create_manual_activity_stores_and_redacts_optional_output(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    session = app.state.db.create_session(session_id="selected", name="term-7", shell="bash")

    with TestClient(app) as client:
        response = client.post("/api/activities", json={
            "command": "captured custom command", "phase": "reporting", "cwd": "/workspace",
            "output": "Finding evidence: password=secret", "session_id": session["id"],
        })
        activity = response.json()
        output = client.get(f"/api/activities/{activity['id']}/output").json()

    assert response.status_code == 201
    assert activity["session_id"] == "selected"
    assert activity["cwd"] == "/workspace"
    assert output[0]["data"] == "Finding evidence: password=[REDACTED]"
    assert bytes(app.state.db.get_chunks(activity["id"])[0]["data"]) == b"Finding evidence: password=secret"


def test_create_manual_activity_rejects_unknown_session(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))

    with TestClient(app) as client:
        response = client.post("/api/activities", json={
            "command": "nmap", "phase": "recon", "session_id": "not-a-session",
        })

    assert response.status_code == 404
    assert app.state.db.list_sessions() == []


def test_create_manual_activity_is_broadcast_to_dashboard_websockets(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))

    with TestClient(app) as client:
        with client.websocket_connect(
            f"/ws/dashboard?token={app.state.tokens.dashboard_token}",
            headers={"origin": "http://127.0.0.1:5173"},
        ) as dashboard:
            response = client.post("/api/activities", json={
                "command": "analyst finding", "phase": "reporting", "output": "Evidence saved.",
            })
            created = response.json()
            session_event = dashboard.receive_json()
            activity_event = dashboard.receive_json()
            assert session_event["type"] == "session.updated"
            assert session_event["payload"]["id"] == created["session_id"]
            assert activity_event["type"] == "activity.created"
            assert activity_event["payload"] == created

        stored = client.get("/api/activities").json()

    assert response.status_code == 201
    assert len([activity for activity in stored if activity["id"] == created["id"]]) == 1


def test_delete_activity_api_cascades_and_broadcasts(tmp_path):
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    app.state.db.create_session(session_id="delete-session")
    activity = app.state.db.create_activity(session_id="delete-session", seq=1, command="echo evidence")
    app.state.db.append_chunk(activity["id"], 1, "output")

    with TestClient(app) as client:
        with client.websocket_connect(
            f"/ws/dashboard?token={app.state.tokens.dashboard_token}",
            headers={"origin": "http://127.0.0.1:5173"},
        ) as dashboard:
            response = client.delete(f"/api/activities/{activity['id']}")
            event = dashboard.receive_json()
        missing = client.delete(f"/api/activities/{activity['id']}")

    assert response.status_code == 200
    assert response.json() == {"deleted": True, "id": activity["id"]}
    assert event["type"] == "activity.deleted"
    assert event["payload"] == {"id": activity["id"]}
    assert app.state.db.get_activity(activity["id"]) is None
    assert app.state.db.get_chunks(activity["id"]) == []
    assert missing.status_code == 404


def test_agent_resumes_acknowledged_commands_after_backend_restart(tmp_path):
    database_path = tmp_path / "db.sqlite3"
    token_path = tmp_path / "tokens"
    app = create_app(Database(database_path), TokenStore(token_path))

    def send_and_ack(agent, kind, payload):
        agent.send_json(msg(kind, payload, ident=kind))
        response = agent.receive_json()
        assert response["type"] == "ack", response
        assert response["id"] == kind

    with TestClient(app) as client:
        with client.websocket_connect(f"/ws/agent?token={app.state.tokens.agent_token}") as agent:
            for session_id in ("s1", "s2"):
                send_and_ack(agent, "session.open", {"session_id": session_id})
                send_and_ack(agent, "command.start", {
                    "session_id": session_id, "seq": 1, "command": "echo captured"})

    # Recreate the app, leaving only SQLite to identify the acknowledged commands.
    app = create_app(Database(database_path), TokenStore(token_path))
    with TestClient(app) as client:
        with client.websocket_connect(f"/ws/agent?token={app.state.tokens.agent_token}") as agent:
            for session_id in ("s1", "s2"):
                for _ in range(2):  # Replayed chunks must remain idempotent.
                    send_and_ack(agent, "output.chunk", {
                        "session_id": session_id, "command_seq": 1, "seq": 1, "data": session_id})
                send_and_ack(agent, "command.interactive", {"session_id": session_id, "command_seq": 1})
                send_and_ack(agent, "command.end", {"session_id": session_id, "seq": 1, "exit_code": 0})

    for session_id in ("s1", "s2"):
        activity = app.state.db.list_activities(session_id)[0]
        assert activity["status"] == "success"
        assert activity["interactive"] == 1
        chunks = app.state.db.get_chunks(activity["id"])
        assert len(chunks) == 1
        assert bytes(chunks[0]["data"]) == session_id.encode()
