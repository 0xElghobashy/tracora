from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketClose

from .api import activities, classifier as classifier_api, recovery as recovery_api, sessions, settings
from .auth import TokenStore
from .classifier.engine import Classifier
from .db.database import Database
from .recovery import RecoveryService
from .retention import cleanup_old_records
from .ws import agent, dashboard

DASHBOARD_DIST = Path(__file__).resolve().parents[2] / "dashboard" / "dist"


class DashboardFiles(StaticFiles):
    """Serve the SPA without turning missing API routes or assets into HTML."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            await WebSocketClose(code=1008)(scope, receive, send)
            return
        await super().__call__(scope, receive, send)

    async def get_response(self, path: str, scope):
        if path.split("/", 1)[0] in {"api", "ws", "health"}:
            raise HTTPException(status_code=404)
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or path.startswith("assets/") or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)


class DashboardHub:
    def __init__(self):
        self.clients = set()

    async def add(self, client):
        self.clients.add(client)

    async def remove(self, client):
        self.clients.discard(client)

    async def broadcast(self, message: dict):
        stale = []
        for client in tuple(self.clients):
            try:
                await client.send_json(message)
            except Exception:
                stale.append(client)
        for client in stale:
            self.clients.discard(client)


async def _retention_loop(database: Database):
    while True:
        await asyncio.sleep(60 * 60)
        cleanup_old_records(database, days=30)


def create_app(db: Database | None = None, tokens: TokenStore | None = None,
               classifier: Classifier | None = None,
               recovery_service: RecoveryService | None = None) -> FastAPI:
    injected_database = db is not None
    data_dir = Path(os.environ.get("TRACORA_DATA_DIR", "~/.local/share/tracora")).expanduser()
    database = db or Database(os.environ.get("TRACORA_DB_PATH", str(data_dir / "tracora.sqlite3")))
    token_store = tokens or TokenStore(data_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await app.state.recovery.apply_startup_policy()
        cleanup_old_records(app.state.db, days=30)
        task = asyncio.create_task(_retention_loop(app.state.db))
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    app = FastAPI(title="Tracora", version="0.1.0", lifespan=lifespan)
    app.state.db = database
    app.state.tokens = token_store
    app.state.classifier = classifier or Classifier()
    app.state.hub = DashboardHub()
    app.state.recovery = recovery_service or RecoveryService(
        database, app.state.classifier, app.state.hub,
        (database.path.parent if injected_database else data_dir) / "agent-spool.jsonl",
    )
    app.include_router(sessions.router)
    app.include_router(activities.router)
    app.include_router(classifier_api.router)
    app.include_router(settings.router)
    app.include_router(recovery_api.router)
    app.include_router(agent.router)
    app.include_router(dashboard.router)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    # Mount last so the backend routes keep their normal HTTP/WS behavior.
    # An unbuilt checkout must still be usable by the agent and Vite dev server.
    if (DASHBOARD_DIST / "index.html").is_file():
        app.mount("/", DashboardFiles(directory=DASHBOARD_DIST, html=True), name="dashboard")

    return app


app = create_app()
