from fastapi import APIRouter, HTTPException, Request

from ..models import SettingUpdate

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def settings(request: Request):
    return {"redaction_patterns": request.app.state.db.get_setting("redaction_patterns", "")}


@router.put("/{key}")
def update_setting(key: str, update: SettingUpdate, request: Request):
    if key != "redaction_patterns":
        raise HTTPException(status_code=404, detail="setting not found")
    try:
        from ..redaction import configured_patterns
        configured_patterns(update.value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.db.set_setting(key, update.value)
    request.app.state.db.audit("setting.updated", key)
    return {"key": key, "value": update.value}
