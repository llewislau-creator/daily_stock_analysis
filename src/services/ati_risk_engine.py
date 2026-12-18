"""ATI research-only risk policy and exact decimal position sizing."""
from decimal import Decimal, InvalidOperation, localcontext, ROUND_FLOOR
from types import MappingProxyType

VERSION = "1.0"
POLICY = MappingProxyType(dict(
    trade_risk=Decimal("0.005"), stock_cap=Decimal("0.15"),
    portfolio_heat=Decimal("0.03"), sector_cap=Decimal("0.30"),
    max_positions=8, min_rr=Decimal("2"),
    drawdown_warning=Decimal("0.05"), drawdown_halt=Decimal("0.10"),
))

def number(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError(name)
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(name) from None
    if not d.is_finite() or d < 0 or (positive and d == 0):
        raise ValueError(name)
    # Bound magnitude and precision for predictable arithmetic and API safety.
    if d > Decimal("1000000000000") or (d and d.adjusted() < -8) or len(d.as_tuple().digits) > 24 or d.as_tuple().exponent < -12:
        raise ValueError(name)
    return d

def size_position(*, equity, cash, entry_low, entry_high, stop_loss, target1,
                  existing_stock_value, existing_sector_value, existing_heat,
                  position_count, existing_symbol, peak_equity, research_regime):
    """Manual snapshot calculator; heat is total dollar loss to stops.
    Inputs are caller supplied, not verified account or execution data.
    Returns hypothetical whole shares only; never authorizes an order.
    """
    out = dict(version=VERSION, status="INVALID", shares=0,
               signal_eligible=False, reasons=[], metrics=None)
    try:
        with localcontext() as ctx:
            ctx.prec = 64
            e = number(equity, "equity", positive=True)
            c = number(cash, "cash")
            lo = number(entry_low, "entry_low", positive=True)
            hi = number(entry_high, "entry_high", positive=True)
            stop = number(stop_loss, "stop_loss", positive=True)
            target = number(target1, "target1", positive=True)
            stock = number(existing_stock_value, "existing_stock_value")
            sector = number(existing_sector_value, "existing_sector_value")
            heat = number(existing_heat, "existing_heat")
            peak = number(peak_equity, "peak_equity", positive=True)
            if not 0 < stop < lo <= hi < target:
                raise ValueError("price_order")
            if type(position_count) is not int or not 0 <= position_count <= 10000 or type(existing_symbol) is not bool:
                raise ValueError("position_count")
            if not stock <= sector <= e or c + sector > e or heat > e or peak < e:
                raise ValueError("account_snapshot")
            if existing_symbol != (stock > 0) or (position_count == 0 and (sector > 0 or heat > 0)) or (existing_symbol and position_count == 0):
                raise ValueError("position_snapshot")
            if research_regime not in ("STRONG_BULL", "BULL", "NEUTRAL", "BEAR", "HIGH_RISK"):
                raise ValueError("research_regime")
            p = POLICY
            risk = hi - stop
            reward = target - hi
            dd = (peak-e)/peak
            reasons = []
            if research_regime in ("BEAR", "HIGH_RISK"):
                reasons.append("MARKET_RESTRICTED")
            if peak-e >= peak*p["drawdown_halt"]:
                reasons.append("DRAWDOWN_HALT")
            if reward < risk*p["min_rr"]:
                reasons.append("RR_TOO_LOW")
            if position_count > p["max_positions"] or (position_count == p["max_positions"] and not existing_symbol):
                reasons.append("POSITION_LIMIT")
            budgets = dict(trade=e*p["trade_risk"], stock=e*p["stock_cap"]-stock,
                           sector=e*p["sector_cap"]-sector, heat=e*p["portfolio_heat"]-heat, cash=c)
            limits = {k: int((max(Decimal(0),v)/(risk if k in ("trade","heat") else hi)).to_integral_value(rounding=ROUND_FLOOR)) for k,v in budgets.items()}
            shares = min(limits.values())
            if shares == 0:
                reasons.append("NO_CAPACITY")
            if reasons:
                shares = 0
            out.update(status="RESTRICTED" if reasons else "RESEARCH_ONLY", shares=shares,
                       reasons=reasons, metrics=dict(
                           risk_per_share=str(risk), rr=str(reward/risk),
                           drawdown_pct=str(dd*100), drawdown_warning=peak-e >= peak*p["drawdown_warning"],
                           budgets={k:str(v) for k,v in budgets.items()}, share_limits=limits,
                           notional=str(hi*shares), planned_loss=str(risk*shares),
                           projected_heat=str(heat+risk*shares)))
            return out
    except (ValueError, InvalidOperation, OverflowError) as exc:
        out["reasons"] = ["INVALID_INPUT"]
        return out
