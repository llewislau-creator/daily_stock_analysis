"""Single-process bounded scanner task and completed-result cache."""
from datetime import datetime, timezone
from threading import Lock, Thread
from time import monotonic, sleep
from uuid import uuid4
from copy import deepcopy
from src.services.ati_stock_universe import UNIVERSE, UNIVERSE_VERSION
from src.services.ati_market_overview import get_market_snapshot
from src.services.ati_market_regime import classify_market
from src.services.ati_scanner_factors import compute_factors
from src.services.stock_service import StockService
from src.services.ati_trade_setup import evaluate_trade_setups
from src.services.ati_strategy_engine import STRATEGIES
import json
from src.services.ati_scanner_ranking import rank_stocks
from src.services.ati_data_quality import assess_daily_history

TTL = 300
_lock = Lock()
_state = dict(status="idle", completed=0, total=len(UNIVERSE), signal_eligible=False)
_result = None
_finished = 0.0

def _now():
    return datetime.now(timezone.utc).isoformat()

def _session():
    return assess_daily_history([])["expected_latest_date"]

def _valid():
    return (_result is not None and monotonic()-_finished < TTL
            and _result["latest_date"] == _session())

def status():
    with _lock:
        out = deepcopy(_state)
        out["cache_valid"] = _valid()
        out["cache_ttl_seconds"] = TTL
        out["progress_percent"] = round(100*out["completed"]/out["total"],2)
        return out

def results():
    with _lock:
        if not _valid():
            return None
        return dict(deepcopy(_result), cache_remaining_seconds=max(0,int(TTL-(monotonic()-_finished))))

def start():
    global _result
    with _lock:
        if _state["status"] == "running":
            return dict(_state), False
        if _valid():
            return dict(_state), False
        _result = None
        _state.clear()
        _state.update(status="running", task_id=uuid4().hex, completed=0,
                      total=len(UNIVERSE), started_at=_now(), signal_eligible=False)
        try:
            Thread(target=_run, daemon=True, name="ati-scanner").start()
        except Exception:
            _state.update(status="failed", reason="Unable to start scanner", finished_at=_now())
            raise
        return dict(_state), True

def _run():
    global _result, _finished
    try:
        b = {s:get_market_snapshot(s) for s in ("SPY","QQQ","IWM","VIX")}
        g = classify_market(b)
        if g.get("score") is None or g.get("latest_date") != _session():
            raise ValueError("Market benchmarks unavailable")
        stocks = []
        strategies = {}
        service = StockService()
        now = datetime.now(timezone.utc)
        for i,s in enumerate(UNIVERSE):
            with _lock:
                _state["current_symbol"] = s
            try:
                history = service.get_history_data(s, period="daily", days=365)
                o = compute_factors(s, history, now=now)
            except Exception:
                o = dict(symbol=s,status="unavailable",signal_eligible=False,reason="Data fetch failed")
            stocks.append(o)
            try:
                if o.get('quality') is None:
                    raise ValueError('History unavailable')
                evaluation = evaluate_trade_setups(s, history, b, g, now=now)
                if evaluation['signal_eligible'] is not False or evaluation['analysis']['signal_eligible'] is not False or any(x['signal_eligible'] is not False for x in evaluation['analysis']['strategies'] + evaluation['setups']):
                    raise ValueError('Signal lock')
                json.dumps(evaluation, allow_nan=False)
                strategies[s] = evaluation
            except Exception:
                strategies[s] = dict(symbol=s,status='unavailable',signal_eligible=False,analysis=dict(signal_eligible=False,reason='Strategy evaluation failed',strategies=[dict(strategy=k,status='UNAVAILABLE',score=None,signal_eligible=False,short_term='UNAVAILABLE',swing='UNAVAILABLE') for k in STRATEGIES]),setups=[])
            with _lock:
                _state["completed"] = i+1
            if i+1 < len(UNIVERSE):
                sleep(3)
        if g["latest_date"] != _session():
            raise ValueError("Session changed during scan")
        r = rank_stocks(stocks,b,g)
        details = {o["symbol"]:o for o in stocks}
        for item in r["unavailable"]:
            item["reason"] = details[item["symbol"]].get("reason",item["reason"])
        with _lock:
            _result = dict(r, task_id=_state["task_id"], universe_version=UNIVERSE_VERSION,
                           latest_date=g["latest_date"], market=g, details=details, strategy_details=strategies,
                           completed_at=_now(), total=len(UNIVERSE))
            _finished = monotonic()
            _state.update(status="completed",finished_at=_now(),current_symbol=None,
                          ranked=len(r["ranked"]),unavailable=len(r["unavailable"]))
    except Exception:
        with _lock:
            _result = None
            _state.update(status="failed",reason="Scanner failed or market session unavailable",
                          finished_at=_now(),current_symbol=None)
