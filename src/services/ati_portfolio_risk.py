"""Manual USD cash-account portfolio snapshot, research only."""
from decimal import Decimal, InvalidOperation, localcontext
import re
from src.services.ati_risk_engine import POLICY, number

VERSION = "1.0"
SECTORS = frozenset(("Communication Services", "Consumer Discretionary",
    "Consumer Staples", "Energy", "Financials", "Health Care", "Industrials",
    "Information Technology", "Materials", "Real Estate", "Utilities"))

def evaluate_portfolio(*, cash, peak_equity, positions):
    out = dict(version=VERSION, status="INVALID", signal_eligible=False,
               reasons=["INVALID_INPUT"], metrics=None, positions=[])
    try:
        with localcontext() as ctx:
            ctx.prec = 64
            cash = number(cash, "cash")
            peak = number(peak_equity, "peak_equity", positive=True)
            if not isinstance(positions, list) or len(positions) > 1000:
                raise ValueError("positions")
            seen, sectors, rows = set(), {}, []
            total = heat = Decimal(0)
            for row in positions:
                if not isinstance(row, dict):
                    raise ValueError("position")
                symbol, sector, shares = row["symbol"], row["sector"], row["shares"]
                if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,9}", symbol) or symbol in seen:
                    raise ValueError("symbol")
                if not isinstance(sector, str) or sector not in SECTORS:
                    raise ValueError("sector")
                if type(shares) is not int or not 1 <= shares <= 1000000000:
                    raise ValueError("shares")
                price = number(row["price"], "price", positive=True)
                stop = number(row["stop_loss"], "stop_loss", positive=True)
                if stop >= price:
                    raise ValueError("stop breached or invalid")
                value, risk = shares*price, shares*(price-stop)
                seen.add(symbol)
                total += value
                heat += risk
                sectors[sector] = sectors.get(sector, Decimal(0)) + value
                rows.append(dict(symbol=symbol, sector=sector, shares=shares,
                    market_value=str(value), planned_loss=str(risk)))
            equity = cash + total
            if not 0 < equity <= Decimal("1000000000000") or peak < equity:
                raise ValueError("equity")
            p = POLICY
            reasons = []
            if len(rows) > p["max_positions"]:
                reasons.append("POSITION_LIMIT")
            if heat >= equity*p["portfolio_heat"]:
                reasons.append("HEAT_LIMIT")
            if any(Decimal(r["market_value"]) > equity*p["stock_cap"] for r in rows):
                reasons.append("STOCK_LIMIT")
            if any(v > equity*p["sector_cap"] for v in sectors.values()):
                reasons.append("SECTOR_LIMIT")
            if peak-equity >= peak*p["drawdown_halt"]:
                reasons.append("DRAWDOWN_HALT")
            out.update(status="RESTRICTED" if reasons else "RESEARCH_ONLY",
                reasons=reasons, positions=rows, metrics=dict(
                equity=str(equity), cash=str(cash), invested=str(total),
                position_count=len(rows), portfolio_heat=str(heat),
                heat_pct=str(100*heat/equity),
                remaining_heat=str(max(Decimal(0),equity*p["portfolio_heat"]-heat)),
                drawdown_pct=str(100*(peak-equity)/peak),
                drawdown_warning=peak-equity >= peak*p["drawdown_warning"],
                sector_values={k:str(v) for k,v in sorted(sectors.items())},
                sector_pct={k:str(100*v/equity) for k,v in sorted(sectors.items())}))
            return out
    except (ValueError, KeyError, TypeError, InvalidOperation, OverflowError):
        return out
