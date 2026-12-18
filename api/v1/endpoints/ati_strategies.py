"""Read-only research results from the shared scanner task."""
from fastapi import APIRouter, Depends, HTTPException, Request
from api.v1.endpoints.ati_scanner import require_session
from src.services import ati_scanner_task as task
from src.services.ati_strategy_engine import STRATEGIES, VERSION
from src.services.ati_stock_universe import UNIVERSE

router = APIRouter(dependencies=[Depends(require_session)])

@router.get("/catalog")
def catalog():
    return dict(version=VERSION, strategies=list(STRATEGIES), modes=["short_term","swing"], total=len(UNIVERSE), signal_eligible=False)

@router.post("/run", status_code=202)
def run(request: Request):
    if request.headers.get("X-ATI-Scanner") != "1":
        raise HTTPException(403,"Scanner request header required")
    state, started = task.start()
    return dict(state, started=started)

@router.get("/status")
def status():
    return task.status()

def fresh():
    r = task.results()
    if r is None or set(r.get("strategy_details",{})) != set(UNIVERSE):
        raise HTTPException(409,"No fresh completed strategy scan")
    return r

@router.get("/results")
def results():
    r = fresh()
    rows = []
    for symbol in UNIVERSE:
        o = r["strategy_details"][symbol]
        rows.append(dict(symbol=symbol,status=o["status"],reason=o["analysis"].get("reason"),
                         strategies=[{k:s.get(k) for k in ("strategy","status","score","short_term","swing","signal_eligible")} for s in o["analysis"]["strategies"]],
                         setups=[{k:s.get(k) for k in ("strategy","mode","status","signal_eligible")} for s in o["setups"]],
                         signal_eligible=False))
    return dict(task_id=r["task_id"],latest_date=r["latest_date"],market=r["market"],total=len(rows),
                stocks=rows,cache_remaining_seconds=r["cache_remaining_seconds"],signal_eligible=False)

@router.get("/stock/{symbol}")
def stock(symbol: str):
    if symbol not in UNIVERSE:
        raise HTTPException(404,"Symbol outside research universe")
    r = fresh()
    return dict(task_id=r["task_id"],latest_date=r["latest_date"],stock=r["strategy_details"][symbol],
                cache_remaining_seconds=r["cache_remaining_seconds"],signal_eligible=False)
