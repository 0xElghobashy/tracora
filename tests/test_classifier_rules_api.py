import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.app.auth import TokenStore
from backend.app.classifier.engine import Classifier
from backend.app.db.database import Database
from backend.app.main import create_app

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient


def envelope(kind, payload, ident="test"):
    return {"v": 1, "type": kind, "id": ident,
            "ts": datetime.now(timezone.utc).isoformat(), "payload": payload}


def app_with_temp_rules(tmp_path):
    rules_path = tmp_path / "rules" / "default.yaml"
    rules_path.parent.mkdir()
    source = Path(__file__).parents[1] / "backend/app/classifier/rules/default.yaml"
    shutil.copyfile(source, rules_path)
    classifier = Classifier(rules_path)
    app = create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"), classifier)
    return app, rules_path


def test_classifier_rules_crud_priority_and_yaml_persistence(tmp_path):
    app, rules_path = app_with_temp_rules(tmp_path)
    with TestClient(app) as client:
        initial = client.get("/api/classifier/rules").json()
        assert initial[0]["name"] == "tracora-notes"

        response = client.post("/api/classifier/rules", json={
            "name": "custom-hydra", "phase": "testing", "pattern": r"(?:^|\s)hydra(?:\s|$)",
            "tool": "hydra", "confidence": 0.91, "position": 0,
        })
        assert response.status_code == 201
        assert client.get("/api/classifier/rules").json()[0]["name"] == "custom-hydra"

        updated = client.put("/api/classifier/rules/custom-hydra", json={
            "phase": "reporting", "pattern": r"(?:^|\s)hydra(?:\s|$)", "confidence": 0.98,
        })
        assert updated.status_code == 200
        assert updated.json()["phase"] == "reporting"
        assert app.state.classifier.classify("hydra -L users.txt").phase == "reporting"
        moved = client.put("/api/classifier/rules/custom-hydra", json={"position": 1})
        assert moved.status_code == 200
        assert client.get("/api/classifier/rules").json()[1]["name"] == "custom-hydra"

        assert client.delete("/api/classifier/rules/custom-hydra").json() == {
            "deleted": True, "name": "custom-hydra",
        }
        assert client.get("/api/classifier/rules/custom-hydra").status_code == 404

    reloaded = Classifier(rules_path)
    assert [rule["name"] for rule in reloaded.list_rules()] == [rule["name"] for rule in initial]
    with app.state.db.connect() as conn:
        audit = [row["event"] for row in conn.execute("SELECT event FROM audit_log ORDER BY id")]
    assert audit == ["classifier.rule_created", "classifier.rule_updated", "classifier.rule_updated", "classifier.rule_deleted"]


@pytest.mark.parametrize("payload", [
    {"name": "invalid-regex", "phase": "recon", "pattern": "["},
    {"name": "invalid-phase", "phase": "uncategorized", "pattern": "hydra"},
])
def test_classifier_rule_validation_returns_422_without_persisting(tmp_path, payload):
    app, _ = app_with_temp_rules(tmp_path)
    before = app.state.classifier.list_rules()
    with TestClient(app) as client:
        response = client.post("/api/classifier/rules", json=payload)
    assert response.status_code == 422
    assert app.state.classifier.list_rules() == before


def test_classifier_rule_duplicate_names_and_missing_updates(tmp_path):
    app, _ = app_with_temp_rules(tmp_path)
    with TestClient(app) as client:
        duplicate = client.post("/api/classifier/rules", json={
            "name": "tracora-notes", "phase": "reporting", "pattern": "never-matches",
        })
        missing = client.put("/api/classifier/rules/not-a-rule", json={"phase": "testing"})
    assert duplicate.status_code == 409
    assert missing.status_code == 404


def test_classifier_rule_changes_apply_to_new_agent_commands_immediately(tmp_path):
    app, _ = app_with_temp_rules(tmp_path)
    with TestClient(app) as client:
        result = client.post("/api/classifier/rules", json={
            "name": "custom-hydra", "phase": "testing", "pattern": r"(?:^|\s)hydra(?:\s|$)",
            "tool": "hydra", "confidence": 0.96, "position": 0,
        })
        assert result.status_code == 201
        with client.websocket_connect(f"/ws/agent?token={app.state.tokens.agent_token}") as agent:
            agent.send_json(envelope("session.open", {"session_id": "new-rule-session"}))
            assert agent.receive_json()["type"] == "ack"
            agent.send_json(envelope("command.start", {
                "session_id": "new-rule-session", "seq": 1, "command": "hydra -L users.txt", "argv": [],
            }))
            assert agent.receive_json()["type"] == "ack"
    activity = app.state.db.list_activities("new-rule-session")[0]
    assert activity["phase"] == "testing"
    assert activity["classifier_rule"] == "custom-hydra"
    assert activity["tool_name"] == "hydra"


def test_rule_change_can_reclassify_existing_uncategorized_activities(tmp_path):
    app, _ = app_with_temp_rules(tmp_path)
    session = app.state.db.create_session(session_id="existing")
    activity = app.state.db.create_activity(session_id="existing", seq=1, command="hydra -L list")
    with TestClient(app) as client:
        response = client.post("/api/classifier/rules", json={
            "name": "custom-hydra", "phase": "testing", "pattern": r"(?:^|\s)hydra(?:\s|$)",
            "tool": "hydra", "position": 0, "reclassify_existing": True,
        })
    assert response.status_code == 201
    updated = app.state.db.get_activity(activity["id"])
    assert updated["phase"] == "testing"
    assert updated["classifier_rule"] == "custom-hydra"
