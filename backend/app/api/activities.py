import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, status

from ..models import ManualActivityCreate
from ..redaction import configured_patterns, redact_text

router = APIRouter(prefix="/api/activities", tags=["activities"])


@router.get("")
def activities(request: Request, session_id: str | None = None, limit: int = 200):
    return request.app.state.db.list_activities(session_id, max(1, min(limit, 1000)))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_manual_activity(payload: ManualActivityCreate, request: Request):
    if payload.session_id is not None and request.app.state.db.get_session(payload.session_id) is None:
        raise HTTPException(status_code=404, detail="session not found")
    try:
        activity = request.app.state.db.create_manual_activity(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc

    hub = request.app.state.hub
    session = request.app.state.db.get_session(activity["session_id"])
    if session is not None:
        await hub.broadcast({
            "v": 1, "type": "session.updated", "id": str(activity["id"]),
            "ts": datetime.now(timezone.utc).isoformat(), "payload": session,
        })
    await hub.broadcast({
        "v": 1, "type": "activity.created", "id": str(activity["id"]),
        "ts": datetime.now(timezone.utc).isoformat(), "payload": activity,
    })
    return activity


@router.get("/{activity_id}")
def activity(activity_id: int, request: Request):
    result = request.app.state.db.get_activity(activity_id)
    if result is None:
        raise HTTPException(status_code=404, detail="activity not found")
    return result


@router.delete("/{activity_id}")
async def delete_activity(activity_id: int, request: Request):
    if not request.app.state.db.delete_activity(activity_id):
        raise HTTPException(status_code=404, detail="activity not found")
    await request.app.state.hub.broadcast({
        "v": 1, "type": "activity.deleted", "id": str(activity_id),
        "ts": datetime.now(timezone.utc).isoformat(), "payload": {"id": activity_id},
    })
    return {"deleted": True, "id": activity_id}


@router.get("/{activity_id}/output")
def output(activity_id: int, request: Request):
    activity = request.app.state.db.get_activity(activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="activity not found")
    patterns = configured_patterns(request.app.state.db.get_setting("redaction_patterns"))
    # Notes are stored as synthetic commands with their text in argv_json, not
    # terminal chunks. Read that existing record so older notes work as well.
    if activity["command"] == "tracora note":
        try:
            arguments = json.loads(activity["argv_json"])
        except (json.JSONDecodeError, TypeError):
            arguments = None
        if isinstance(arguments, list) and arguments and all(isinstance(value, str) for value in arguments):
            return [{"id": None, "activity_id": activity_id, "seq": 0,
                     "created_at": activity["started_at"],
                     "data": redact_text(" ".join(arguments), patterns)}]
    return [{**chunk, "data": redact_text(bytes(chunk["data"]).decode("utf-8", errors="replace"), patterns)}
            for chunk in request.app.state.db.get_chunks(activity_id)]
