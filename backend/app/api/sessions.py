from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("")
def sessions(request: Request, limit: int = 100):
    return request.app.state.db.list_sessions(max(1, min(limit, 500)))


@router.get("/{session_id}")
def session(session_id: str, request: Request):
    result = request.app.state.db.get_session(session_id)
    if result is None:
        raise HTTPException(status_code=404, detail="session not found")
    return result
