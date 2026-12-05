from fastapi import APIRouter, HTTPException, Request

from ..models import RecoverySettings, RecoverySettingsUpdate, SettingUpdate

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def settings(request: Request):
    recovery = RecoverySettings.model_validate(request.app.state.db.get_workspace_settings()).model_dump()
    return {"redaction_patterns": request.app.state.db.get_setting("redaction_patterns", ""), **recovery}


@router.put("")
def update_recovery_settings(update: RecoverySettingsUpdate, request: Request):
    changes = update.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="provide at least one recovery setting")
    current = request.app.state.db.get_workspace_settings()
    try:
        merged = RecoverySettings.model_validate({**current, **changes})
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.db.set_workspace_settings(merged.model_dump())
    return settings(request)


@router.put("/{key}")
def update_setting(key: str, update: SettingUpdate, request: Request):
    if key == "redaction_patterns":
        try:
            from ..redaction import configured_patterns
            configured_patterns(update.value)
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        request.app.state.db.set_setting(key, update.value)
        request.app.state.db.audit("setting.updated", key)
        return {"key": key, "value": update.value}
    if key not in {"recovery_mode", "history_import_sources", "history_import_scope", "history_import_limit"}:
        raise HTTPException(status_code=404, detail="setting not found")
    try:
        import json
        raw = update.value
        if key == "history_import_sources":
            raw = json.loads(raw)
        elif key == "history_import_limit":
            raw = int(raw)
        merged = RecoverySettings.model_validate({**request.app.state.db.get_workspace_settings(), key: raw})
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.db.set_workspace_settings(merged.model_dump())
    return {"key": key, "value": merged.model_dump()[key]}
