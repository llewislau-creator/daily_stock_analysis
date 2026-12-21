"""Historical research sizing gate; never authorizes live orders."""
from src.services.ati_market_regime import classify_market
from src.services.ati_risk_engine import size_position
from src.services.ati_point_in_time import timestamp, calendar

def historical_size(bounds, regime, *, as_of, manifest_id, account):
    def blocked(reason):
        return dict(status="RESTRICTED",shares=0,reasons=[reason],signal_eligible=False,
                    execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
    try:
        stamp=timestamp(as_of)
        d=stamp.tz_convert("America/New_York").date().isoformat()
        cal=calendar(bounds)
        if not bounds["start"]<=d<=bounds["end"] or not cal.is_session(d) or stamp!=cal.session_close(d):
            return blocked("NOT_DECISION_CLOSE")
        if not manifest_id or regime["manifest_id"]!=manifest_id or timestamp(regime["as_of"])!=stamp or regime["decision_session"] is not True:
            return blocked("REGIME_CONTEXT_MISMATCH")
        if any(regime.get(k) is not False for k in ("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified")):
            return blocked("RESEARCH_LOCK_MISMATCH")
        ref=classify_market(regime["benchmarks"])
        if any(regime.get(k)!=v for k,v in ref.items()) or ref.get("latest_date")!=d:
            return blocked("REGIME_UNAVAILABLE")
        label=ref["research_regime"]
        if label not in ("STRONG_BULL","BULL","NEUTRAL"):
            return blocked("MARKET_RESTRICTED")
        result=size_position(**account,research_regime=label)
        result.update(execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
        return result
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return blocked("INVALID_CONTEXT")
