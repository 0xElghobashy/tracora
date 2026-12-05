import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import main as main_module
from backend.app import server
from backend.app.auth import TokenStore
from backend.app.db.database import Database
from tracora_agent import cli


@pytest.fixture
def dashboard_app(tmp_path, monkeypatch):
    dist = tmp_path / "dashboard" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><div id="root">dashboard-entry</div>', encoding="utf-8")
    (dist / "assets" / "app.js").write_text('console.log("built asset");', encoding="utf-8")
    (tmp_path / "private.txt").write_text("not-a-dashboard-file", encoding="utf-8")
    monkeypatch.setattr(main_module, "DASHBOARD_DIST", dist)
    return main_module.create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))


def test_dashboard_serves_assets_and_spa_routes_from_any_directory(dashboard_app, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with TestClient(dashboard_app) as client:
        for path in ("/", "/operations", "/sessions/term-1"):
            response = client.get(path)
            assert response.status_code == 200
            assert "dashboard-entry" in response.text
            assert response.headers["content-type"].startswith("text/html")
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200
        assert asset.text == 'console.log("built asset");'
        assert "javascript" in asset.headers["content-type"]
        assert client.head("/operations").status_code == 200
        assert client.head("/operations").content == b""
        assert client.post("/operations").status_code == 405


def test_backend_routes_stay_available_with_dashboard_mounted(dashboard_app):
    with TestClient(dashboard_app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/api/sessions").json() == []
        assert client.get("/api/activities").json() == []
        assert client.get("/api/settings").json() == {
            "redaction_patterns": "", "recovery_mode": "recover_all",
            "history_import_sources": ["spool", "bash", "zsh"],
            "history_import_scope": "count", "history_import_limit": 50,
        }
        response = client.put("/api/settings/redaction_patterns", json={"value": "[]"})
        assert response.json() == {"key": "redaction_patterns", "value": "[]"}
        with client.websocket_connect(
            f"/ws/dashboard?token={dashboard_app.state.tokens.dashboard_token}",
            headers={"origin": "http://127.0.0.1:8765"},
        ):
            pass


@pytest.mark.parametrize("path", [
    "/api", "/api/unknown", "/ws", "/ws/unknown", "/health/unknown",
    "/assets/missing.js", "/assets/missing", "/missing.css", "/%2e%2e/private.txt",
])
def test_missing_backend_routes_and_assets_never_return_spa_html(dashboard_app, path):
    with TestClient(dashboard_app) as client:
        response = client.get(path)
        assert response.status_code == 404
        assert "dashboard-entry" not in response.text
        assert "not-a-dashboard-file" not in response.text


def test_unknown_websocket_route_closes_cleanly(dashboard_app):
    with TestClient(dashboard_app) as client:
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect("/ws/unknown"):
                pass
        assert error.value.code == 1008


def test_backend_can_start_before_dashboard_is_built(tmp_path, monkeypatch):
    monkeypatch.setattr(main_module, "DASHBOARD_DIST", tmp_path / "not-built")
    app = main_module.create_app(Database(tmp_path / "db.sqlite3"), TokenStore(tmp_path / "tokens"))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/sessions").json() == []
        assert client.get("/").status_code == 404


@pytest.mark.parametrize("entry_point", [server.main, cli.serve])
@pytest.mark.parametrize("port", [None, "9000"])
def test_serve_prints_backend_dashboard_url_and_always_binds_loopback(
    dashboard_app, monkeypatch, capsys, entry_point, port,
):
    monkeypatch.setattr(main_module, "app", dashboard_app)
    monkeypatch.delenv("TRACORA_PORT", raising=False)
    monkeypatch.setenv("TRACORA_DASHBOARD_URL", "http://127.0.0.1:5173")
    monkeypatch.setenv("TRACORA_HOST", "0.0.0.0")
    if port is not None:
        monkeypatch.setenv("TRACORA_PORT", port)
    calls = []
    monkeypatch.setattr(server.uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    entry_point()
    expected_port = int(port or "8765")
    assert calls == [(dashboard_app, {"host": "127.0.0.1", "port": expected_port})]
    assert capsys.readouterr().out.strip() == (
        f"Dashboard: http://127.0.0.1:{expected_port}/?token={dashboard_app.state.tokens.dashboard_token}"
    )
