"""Research-only pretrade gate. Public entry point never accepts market or price overrides."""
from decimal import Decimal, InvalidOperation, localcontext, ROUND_CEILING
from math import isfinite
from src.services.ati_portfolio_risk import evaluate_portfolio, SECTORS
from src.services.ati_risk_engine import size_position
from src.services.ati_stock_universe import UNIVERSE
from src.services.ati_strategy_engine import STRATEGIES
from src.services import ati_scanner_task

VERSION = "1.0"
REQUIRED = ("ohlcv","duplicates","ordering","adjustment_basis","exchange_calendar","freshness","missing_sessions")

def evaluate_pretrade(*, task_id, symbol, strategy, mode, sector, cash, peak_equity, positions):
    out = dict(version=VERSION,status="INVALID",shares=0,signal_eligible=False,
               reasons=[],portfolio=None,sizing=None,task_id=None,latest_date=None,
               limitations=["Manual USD portfolio and sector classification are not independently verified.",
                            "Adjusted historical scenario; no fees, slippage or gap model."])
    def reject(reason,status="RESTRICTED"):
        return dict(out,status=status,reasons=[reason])
    try:
        if not isinstance(task_id,str) or not task_id or symbol not in UNIVERSE or strategy not in STRATEGIES or mode not in ("short_term","swing") or not isinstance(sector,str) or sector not in SECTORS:
            return reject("INVALID_SELECTION","INVALID")
        portfolio = evaluate_portfolio(cash=cash,peak_equity=peak_equity,positions=positions)
        out["portfolio"] = portfolio
        if portfolio["status"] == "INVALID":
            return reject("INVALID_PORTFOLIO","INVALID")
        if portfolio["status"] != "RESEARCH_ONLY":
            return dict(out,status="RESTRICTED",reasons=portfolio["reasons"])
        snapshot = ati_scanner_task.results()
        if not snapshot or snapshot.get("task_id") != task_id or snapshot.get("cache_remaining_seconds",0)<=0:
            return reject("STALE_OR_MISSING_SCAN")
        out.update(task_id=task_id,latest_date=snapshot["latest_date"])
        market = snapshot["market"]
        score = market.get("score")
        if snapshot.get("signal_eligible") is not False or market.get("signal_eligible") is not False or market.get("version")!="1" or market.get("regime")!="UNVERIFIED" or market.get("latest_date")!=out["latest_date"] or type(score) not in (int,float) or not isfinite(score) or not 0<=score<=100:
            return reject("MARKET_UNAVAILABLE")
        regime = market.get("research_regime")
        if regime in ("BEAR","HIGH_RISK"):
            return reject("MARKET_RESTRICTED")
        if regime not in ("STRONG_BULL","BULL","NEUTRAL"):
            return reject("MARKET_UNAVAILABLE")
        detail = snapshot["strategy_details"][symbol]
        if detail.get("symbol")!=symbol or detail.get("status")!="research_only" or detail.get("signal_eligible") is not False or detail.get("latest_date")!=out["latest_date"]:
            return reject("STRATEGY_UNAVAILABLE")
        a = detail["analysis"]
        q = a["quality"]
        if a.get("signal_eligible") is not False or a.get("latest_date")!=out["latest_date"] or a.get("market_regime")!=regime or q.get("status")=="fail" or any(q["checks"].get(k)!="pass" for k in REQUIRED):
            return reject("QUALITY_OR_CONTEXT_UNAVAILABLE")
        tf = a["timeframes"]
        if tf.get("signal_eligible") is not False or tf.get("latest_date")!=out["latest_date"] or tf.get(mode)!="ALIGNED":
            return reject("TIMEFRAME_RESTRICTED")
        rules = [x for x in a["strategies"] if x["strategy"]==strategy]
        setups = [x for x in detail["setups"] if x["strategy"]==strategy and x["mode"]==mode]
        if len(rules)!=1 or len(setups)!=1:
            return reject("SETUP_UNAVAILABLE")
        rule, setup = rules[0], setups[0]
        if rule.get("signal_eligible") is not False or rule.get("status") not in ("READY","TRIGGERED") or rule.get(mode)!="ALIGNED" or setup.get("signal_eligible") is not False or setup.get("status")!="RESEARCH_SCENARIO":
            return reject("SETUP_RESTRICTED")
        levels = setup["levels"]
        # Round conservatively to cents for USD research scenarios.
        with localcontext() as ctx:
            ctx.prec=64
            from decimal import ROUND_FLOOR
            prices={k:Decimal(str(levels[k])).quantize(Decimal(".01"),rounding=ROUND_CEILING if k.startswith("entry") else ROUND_FLOOR) for k in ("entry_low","entry_high","stop_loss","target1")}
        existing = next((p for p in portfolio["positions"] if p["symbol"]==symbol),None)
        if existing and existing["sector"]!=sector:
            return reject("SECTOR_MISMATCH","INVALID")
        m=portfolio["metrics"]
        sizing=size_position(equity=m["equity"],cash=m["cash"],**prices,
            existing_stock_value=existing["market_value"] if existing else 0,
            existing_sector_value=m["sector_values"].get(sector,0),
            existing_heat=m["portfolio_heat"],position_count=m["position_count"],
            existing_symbol=existing is not None,peak_equity=peak_equity,research_regime=regime)
        # Recheck cache after calculation; never return positive sizing from expired task.
        fresh=ati_scanner_task.results()
        if not fresh or fresh.get("task_id")!=task_id or fresh.get("cache_remaining_seconds",0)<=0:
            return reject("STALE_OR_MISSING_SCAN")
        out.update(status=sizing["status"],shares=sizing["shares"],reasons=sizing["reasons"],
                   sizing=sizing,levels={k:str(v) for k,v in prices.items()},research_regime=regime)
        return out
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError):
        return reject("INVALID_CONTEXT","INVALID")
