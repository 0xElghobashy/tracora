from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/recovery", tags=["recovery"])


@router.get("")
@router.get("/status")
def status(request: Request):
    service = request.app.state.recovery
    try:
        settings = service.settings()
        return {
            **settings,
            "recovery_mode": settings["recovery_mode"],
            "pending_spool_events": service.pending_spool_count(),
        }
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/sync")
async def sync(request: Request):
    try:
        return await request.app.state.recovery.sync()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/discard")
@router.post("/discard-spool")
async def discard_spool(request: Request):
    try:
        discarded = request.app.state.recovery.discard_spool()
        await request.app.state.recovery.broadcast_refresh()
        return {"discarded": discarded, "pending_spool_events": 0}
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
