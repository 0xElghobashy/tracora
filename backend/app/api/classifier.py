from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, status

from ..models import ClassifierPatternValidation, ClassifierRuleCreate, ClassifierRuleUpdate

router = APIRouter(prefix="/api/classifier/rules", tags=["classifier"])


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _broadcast_reclassified(request: Request, activities: list[dict]) -> None:
    for activity in activities:
        await request.app.state.hub.broadcast({
            "v": 1, "type": "activity.updated", "id": str(activity["id"]),
            "ts": _timestamp(), "payload": activity,
        })


@router.get("")
def list_rules(request: Request):
    return request.app.state.classifier.list_rules()


@router.post("/validate")
def validate_pattern(payload: ClassifierPatternValidation, request: Request):
    try:
        request.app.state.classifier.validate_pattern(payload.pattern)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"valid": True}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_rule(payload: ClassifierRuleCreate, request: Request):
    values = payload.model_dump()
    position = values.pop("position")
    reclassify = values.pop("reclassify_existing")
    try:
        rule = request.app.state.classifier.add_rule(values, position)
    except ValueError as exc:
        code = 409 if "already exists" in str(exc) else 422
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    request.app.state.db.audit("classifier.rule_created", rule["name"])
    if reclassify:
        await _broadcast_reclassified(request, request.app.state.db.reclassify_uncategorized(request.app.state.classifier))
    return rule


@router.put("/{rule_name}")
async def update_rule(rule_name: str, payload: ClassifierRuleUpdate, request: Request):
    values = payload.model_dump(exclude_unset=True)
    position = values.pop("position", None)
    reclassify = values.pop("reclassify_existing", False)
    if not values and position is None:
        raise HTTPException(status_code=422, detail="provide a rule field or a new position")
    try:
        rule = request.app.state.classifier.update_rule(rule_name, values, position)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="classifier rule not found") from exc
    except ValueError as exc:
        code = 409 if "already exists" in str(exc) else 422
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    request.app.state.db.audit("classifier.rule_updated", rule_name)
    if reclassify:
        await _broadcast_reclassified(request, request.app.state.db.reclassify_uncategorized(request.app.state.classifier))
    return rule


@router.delete("/{rule_name}")
def delete_rule(rule_name: str, request: Request):
    if not request.app.state.classifier.delete_rule(rule_name):
        raise HTTPException(status_code=404, detail="classifier rule not found")
    request.app.state.db.audit("classifier.rule_deleted", rule_name)
    return {"deleted": True, "name": rule_name}
