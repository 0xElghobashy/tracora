from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime, timezone
import secrets

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ..classifier.engine import Classifier
from ..models import Envelope
from ..redaction import configured_patterns, redact_text

router = APIRouter()


def envelope(message_type: str, payload: dict, message_id: str = "server") -> dict:
    return {"v": 1, "type": message_type, "id": message_id,
            "ts": datetime.now(timezone.utc).isoformat(), "payload": payload}


async def send_error(ws: WebSocket, detail: str) -> None:
    await ws.send_json(envelope("error", {"detail": detail}))


@router.websocket("/ws/agent")
async def agent_socket(ws: WebSocket):
    token = ws.query_params.get("token", "")
    if not token or not secrets.compare_digest(token, ws.app.state.tokens.agent_token):
        await ws.close(code=4401)
        return
    await ws.accept()
    db = ws.app.state.db
    classifier = ws.app.state.classifier
    last_received: dict[str, int] = {}
    session_metadata: dict[str, dict] = {}

    def activity_id_for(session_id: str, seq: int) -> int | None:
        # A reconnect may resume with output/end after command.start was acknowledged.
        activity = db.get_activity_by_sequence(session_id, seq)
        return activity["id"] if activity else None

    try:
        while True:
            raw = await ws.receive_json()
            try:
                msg = Envelope.model_validate(raw)
            except (ValidationError, TypeError, ValueError) as exc:
                await send_error(ws, f"invalid message: {exc}")
                continue
            p = msg.payload
            try:
                if p.get("source") == "spool":
                    settings = db.get_workspace_settings()
                    if settings["recovery_mode"] != "recover_all" or "spool" not in settings["history_import_sources"]:
                        await ws.send_json(envelope("ack", {"last_received_seq": int(p.get("seq", 0) or 0)}, msg.id))
                        continue
                if msg.type == "hello":
                    await ws.send_json(envelope("hello.ack", {"protocol": 1}, msg.id))
                    await ws.send_json(envelope("config.update", {"heartbeat_seconds": 30}, msg.id))
                elif msg.type == "session.open":
                    session_id = str(p["session_id"])
                    metadata = {
                        "name": str(p.get("name", "")), "shell": str(p.get("shell", "")),
                        "tty": str(p.get("tty", "")), "pid": p.get("pid"),
                        "hostname": str(p.get("hostname", "")), "started_at": p.get("started_at"),
                    }
                    session_metadata[session_id] = metadata
                    session = db.create_session(
                        session_id=session_id, **metadata)
                    await ws.app.state.hub.broadcast(envelope("session.updated", session))
                elif msg.type == "session.close":
                    session_id = str(p["session_id"])
                    session = db.close_session(session_id, p.get("ended_at"))
                    if session is None:
                        raise ValueError("unknown session")
                    await ws.app.state.hub.broadcast(envelope("session.updated", session))
                elif msg.type == "command.start":
                    session_id = str(p["session_id"])
                    command = str(p["command"])
                    argv = p.get("argv", [])
                    if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
                        raise ValueError("argv must be a list of strings")
                    requested_phase = p.get("phase")
                    if requested_phase is not None and requested_phase not in {"recon", "testing", "reporting", "uncategorized"}:
                        raise ValueError("invalid activity phase")
                    ingestion_source = p.get("source", "live")
                    if ingestion_source not in {"live", "spool"}:
                        raise ValueError("invalid activity ingestion source")
                    metadata = session_metadata.get(session_id, {})
                    session, session_created = db.ensure_session(
                        session_id,
                        name=str(p.get("session_name") or p.get("name") or metadata.get("name") or session_id),
                        shell=str(p.get("shell") or metadata.get("shell") or "bash"),
                        tty=str(p.get("tty") or metadata.get("tty") or "pts/0"),
                        pid=p.get("pid", metadata.get("pid")),
                        hostname=str(p.get("hostname") or metadata.get("hostname") or "local"),
                        started_at=p.get("session_started_at") or metadata.get("started_at"),
                    )
                    if session_created:
                        await ws.app.state.hub.broadcast(envelope("session.updated", session))
                    classified = classifier.classify(command, argv)
                    activity = db.create_activity(session_id=session_id, seq=int(p["seq"]), command=command,
                        argv=argv, cwd=str(p.get("cwd", "")), interactive=bool(p.get("interactive", False)),
                        truncated=bool(p.get("truncated", False)), phase=requested_phase or classified.phase,
                        classifier_rule=classified.rule, classifier_confidence=classified.confidence,
                        tool_name=classified.tool_name, phase_source="manual" if requested_phase else "auto",
                        ingestion_source=ingestion_source,
                        started_at=p.get("started_at"))
                    last_received[session_id] = max(last_received.get(session_id, 0), int(p["seq"]))
                    await ws.app.state.hub.broadcast(envelope("activity.created", activity))
                elif msg.type == "command.interactive":
                    session_id = str(p["session_id"])
                    command_seq = int(p.get("command_seq", p.get("seq")))
                    activity_id = activity_id_for(session_id, command_seq)
                    if activity_id is None:
                        raise ValueError("unknown activity")
                    activity = db.set_activity_interactive(activity_id)
                    if activity:
                        await ws.app.state.hub.broadcast(envelope("activity.updated", activity))
                elif msg.type == "output.chunk":
                    session_id = str(p["session_id"])
                    command_seq = int(p["command_seq"])
                    activity_id = p.get("activity_id") or activity_id_for(session_id, command_seq)
                    if activity_id is None:
                        raise ValueError("unknown activity for output chunk")
                    if "data_base64" in p:
                        try:
                            data = base64.b64decode(p["data_base64"], validate=True)
                        except (binascii.Error, ValueError) as exc:
                            raise ValueError("invalid base64 output chunk") from exc
                    else:
                        data = p.get("data", "")
                    chunk_seq = int(p["seq"])
                    db.append_chunk(int(activity_id), chunk_seq, data, p.get("created_at"))
                    patterns = configured_patterns(db.get_setting("redaction_patterns"))
                    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
                    await ws.app.state.hub.broadcast(envelope("output.chunk", {
                        "activity_id": int(activity_id), "seq": chunk_seq, "data": redact_text(text, patterns)}))
                    last_received[session_id] = max(last_received.get(session_id, 0), chunk_seq)
                elif msg.type == "command.end":
                    activity_id = p.get("activity_id")
                    if activity_id is None:
                        activity_id = activity_id_for(str(p["session_id"]), int(p["seq"]))
                    if activity_id is None:
                        raise ValueError("unknown activity")
                    exit_code = p.get("exit_code")
                    status = p.get("status", "success" if exit_code == 0 else "failed")
                    if status not in {"success", "failed", "interrupted"}:
                        raise ValueError("invalid activity end status")
                    activity = db.finish_activity(int(activity_id), status=status,
                                                  exit_code=exit_code, ended_at=p.get("ended_at"),
                                                  duration_ms=p.get("duration_ms"))
                    if activity is None:
                        raise ValueError("unknown activity")
                    await ws.app.state.hub.broadcast(envelope("activity.updated", activity))
                elif msg.type == "heartbeat":
                    await ws.send_json(envelope("config.update", {"heartbeat_seconds": 30}, msg.id))
                else:
                    raise ValueError(f"unsupported message type: {msg.type}")
                await ws.send_json(envelope("ack", {"last_received_seq": last_received.get(str(p.get("session_id", "")),
                    int(p.get("seq", 0)) if isinstance(p.get("seq", 0), int) else 0)}, msg.id))
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                await send_error(ws, str(exc))
    except WebSocketDisconnect:
        return
