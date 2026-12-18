"""Manual live integration diagnostic; no orders or database writes by this script."""
import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from src.services.stock_service import StockService
from src.services.ati_market_overview import get_market_snapshot
from src.services.ati_market_regime import classify_market
from src.services.ati_trade_setup import evaluate_trade_setups
from src.services.ati_stock_universe import UNIVERSE

def main():
    now = datetime.now(timezone.utc)
    path = Path("/app/data") / ("ati_strategy_test_" + now.strftime("%Y%m%dT%H%M%S%fZ") + ".jsonl")
    benchmarks = {k: get_market_snapshot(k) for k in ("SPY","QQQ","IWM","VIX")}
    regime = classify_market(benchmarks)
    print("MARKET:", regime, flush=True)
    if regime.get("score") is None or regime.get("signal_eligible") is not False:
        raise SystemExit("Market context unavailable or unsafe")
    service = StockService()
    results, errors = [], []
    with path.open("x", encoding="utf-8") as log:
        def record(value):
            log.write(json.dumps(value, default=str, allow_nan=False) + "\n")
            log.flush()
        record(dict(type="market", regime=regime, started_at=now.isoformat()))
        print("REPORT:", path, flush=True)
        for i, symbol in enumerate(UNIVERSE, 1):
            print("PROCESSING:", i, "/", len(UNIVERSE), symbol, flush=True)
            try:
                history = service.get_history_data(symbol, period="daily", days=365)
                result = evaluate_trade_setups(symbol, history, benchmarks, regime, now=now)
                record(dict(type="stock", result=result))
                results.append(result)
                print("COMPLETED:", i, symbol, result["status"], dict(Counter(x["status"] for x in result["setups"])), flush=True)
                if result["status"] != "research_only":
                    print("REASON:", result["analysis"].get("reason"), result["analysis"].get("quality"), flush=True)
            except Exception as exc:
                errors.append(symbol)
                record(dict(type="error", symbol=symbol, error=type(exc).__name__))
                print("ERROR:", symbol, type(exc).__name__, flush=True)
            if i < len(UNIVERSE):
                time.sleep(3)
        locked = len(results) == len(UNIVERSE) and regime.get("signal_eligible") is False and all(o["signal_eligible"] is False and o["analysis"]["signal_eligible"] is False and all(x["signal_eligible"] is False for x in o["analysis"]["strategies"] + o["setups"]) for o in results)
        summary = dict(PROCESSED=len(results), RESEARCH_ONLY=sum(o["status"]=="research_only" for o in results), UNAVAILABLE=[o["symbol"] for o in results if o["status"]!="research_only"], STRATEGY_RECORDS=sum(len(o["analysis"]["strategies"]) for o in results), STRATEGY_STATUS=dict(Counter(x["status"] for o in results for x in o["analysis"]["strategies"])), SETUP_RECORDS=sum(len(o["setups"]) for o in results), SETUP_STATUS=dict(Counter(x["status"] for o in results for x in o["setups"])), ERRORS=errors, SIGNAL_LOCK=locked)
        record(dict(type="summary", **summary))
        print("SUMMARY", flush=True)
        for key, value in summary.items():
            print(key + ":", value, flush=True)

if __name__ == "__main__":
    main()
