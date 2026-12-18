"""Authenticated ATI scanner endpoints."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from src.auth import COOKIE_NAME, is_auth_enabled, verify_session
from src.services.ati_stock_universe import UNIVERSE, UNIVERSE_VERSION
from src.services import ati_scanner_task as task

def require_session(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not is_auth_enabled():
        raise HTTPException(503,"Scanner requires enabled authentication")
    cookie = request.cookies.get(COOKIE_NAME)
    if not cookie or not verify_session(cookie):
        raise HTTPException(401,"Login required")

router = APIRouter(dependencies=[Depends(require_session)])

@router.get("/universe")
def universe():
    return dict(version=UNIVERSE_VERSION,symbols=list(UNIVERSE),total=len(UNIVERSE),signal_eligible=False)

@router.post("/run",status_code=202)
def run(request: Request):
    # Require explicit non-simple request header to prevent cross-site form submission.
    if request.headers.get("X-ATI-Scanner") != "1":
        raise HTTPException(403,"Scanner request header required")
    state, started = task.start()
    return dict(state,started=started)

@router.get("/status")
def status():
    return task.status()

@router.get("/results")
def results():
    r = task.results()
    if r is None:
        raise HTTPException(409,"No fresh completed scan")
    r.pop("details",None)
    r.pop("strategy_details",None)
    return r

@router.get("/stock/{symbol}")
def stock(symbol: str):
    if symbol not in UNIVERSE:
        raise HTTPException(404,"Symbol outside research universe")
    r = task.results()
    if r is None:
        raise HTTPException(409,"No fresh completed scan")
    item = next(x for x in r["ranked"]+r["unavailable"] if x["symbol"]==symbol)
    return dict(task_id=r["task_id"],latest_date=r["latest_date"],ranking=item,
                stock=r["details"][symbol],cache_remaining_seconds=r["cache_remaining_seconds"],
                signal_eligible=False)
