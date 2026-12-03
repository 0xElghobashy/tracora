from __future__ import annotations

from datetime import datetime, timezone
import secrets
from urllib.parse import urlparse

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ..models import Envelope, PhaseReassignment

router = APIRouter()


@router.websocket("/ws/dashboard")
async def dashboard_socket(ws: WebSocket):
    origin = ws.headers.get("origin", "")
    parsed_origin = urlparse(origin)
    if parsed_origin.scheme not in {"http", "https"} or parsed_origin.hostname not in {"127.0.0.1", "localhost"}:
        await ws.close(code=4403)
        return
    if not secrets.compare_digest(ws.query_params.get("token", ""), ws.app.state.tokens.dashboard_token):
        await ws.close(code=4401)
        return
    await ws.accept()
    await ws.app.state.hub.add(ws)
    try:
        while True:
            raw = await ws.receive_json()
            try:
                msg = Envelope.model_validate(raw)
            except (ValidationError, TypeError, ValueError):
                await ws.send_json({"v": 1, "type": "error", "id": "server", "ts": datetime.now(timezone.utc).isoformat(),
                                    "payload": {"detail": "invalid message"}})
                continue
            if msg.type != "activity.reassign_phase":
                await ws.send_json({"v": 1, "type": "error", "id": msg.id, "ts": datetime.now(timezone.utc).isoformat(),
                                    "payload": {"detail": "unsupported dashboard message"}})
                continue
            try:
                request = PhaseReassignment.model_validate(msg.payload)
            except ValidationError:
                await ws.send_json({"v": 1, "type": "error", "id": msg.id, "ts": datetime.now(timezone.utc).isoformat(),
                                    "payload": {"detail": "invalid phase reassignment"}})
                continue
            activity = ws.app.state.db.reassign_phase(request.activity_id, request.phase)
            if activity is None:
                await ws.send_json({"v": 1, "type": "error", "id": msg.id, "ts": datetime.now(timezone.utc).isoformat(),
                                    "payload": {"detail": "activity not found"}})
                continue
            ws.app.state.db.audit("activity.phase_reassigned", f"{request.activity_id}:{request.phase}")
            event = {"v": 1, "type": "activity.phase_changed", "id": msg.id,
                     "ts": datetime.now(timezone.utc).isoformat(), "payload": activity}
            await ws.app.state.hub.broadcast(event)
    except WebSocketDisconnect:
        pass
    finally:
        await ws.app.state.hub.remove(ws)
