from fastapi import APIRouter, HTTPException, Request

from ..redaction import configured_patterns, redact_text

router = APIRouter(prefix="/api/activities", tags=["activities"])


@router.get("")
def activities(request: Request, session_id: str | None = None, limit: int = 200):
    return request.app.state.db.list_activities(session_id, max(1, min(limit, 1000)))


@router.get("/{activity_id}")
def activity(activity_id: int, request: Request):
    result = request.app.state.db.get_activity(activity_id)
    if result is None:
        raise HTTPException(status_code=404, detail="activity not found")
    return result


@router.get("/{activity_id}/output")
def output(activity_id: int, request: Request):
    if request.app.state.db.get_activity(activity_id) is None:
        raise HTTPException(status_code=404, detail="activity not found")
    patterns = configured_patterns(request.app.state.db.get_setting("redaction_patterns"))
    return [{**chunk, "data": redact_text(bytes(chunk["data"]).decode("utf-8", errors="replace"), patterns)}
            for chunk in request.app.state.db.get_chunks(activity_id)]
