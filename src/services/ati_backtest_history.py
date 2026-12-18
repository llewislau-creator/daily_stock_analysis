"""Historical research storage; no scheduled downloads or trading integration."""
import argparse
import hashlib
import json
import math
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import exchange_calendars as xc
from src.services.ati_stock_universe import UNIVERSE, UNIVERSE_VERSION

SYMBOLS = (*UNIVERSE, "SPY", "QQQ", "IWM", "VIX")
DB = Path("/app/data/ati_backtest_history.db")
FIELDS = ("Open","High","Low","Close","Adj Close","Volume","Dividends","Stock Splits")
VERSION = "1"

def window(now=None):
    stamp = pd.Timestamp(now or datetime.now(timezone.utc))
    if stamp.tzinfo is None:
        raise ValueError("Timezone required")
    today = stamp.tz_convert("America/New_York").normalize().tz_localize(None)
    cal = xc.get_calendar("XNYS", start=today-pd.DateOffset(years=8), end=today+pd.Timedelta(days=30))
    recent = cal.sessions_in_range(today-pd.Timedelta(days=14),today)
    end = [s for s in recent if cal.session_close(s)<=stamp][-1]
    start = end-pd.DateOffset(years=5)
    warmup = start-pd.DateOffset(years=1)
    return dict(start=start.date().isoformat(), warmup=warmup.date().isoformat(),
                end=end.date().isoformat(), end_exclusive=(end+pd.Timedelta(days=1)).date().isoformat())

def fetch(symbol, bounds):
    if symbol not in SYMBOLS:
        raise ValueError("Unknown symbol")
    import yfinance as yf
    frame = yf.Ticker("^VIX" if symbol=="VIX" else symbol).history(
        start=bounds["warmup"],end=bounds["end_exclusive"],interval="1d",
        auto_adjust=False,actions=True,repair=False,raise_errors=True,timeout=30)
    if frame.empty:
        raise ValueError("Empty history")
    rows=[]
    for idx, row in frame.iterrows():
        day=idx.date().isoformat()
        values={}
        for key in FIELDS:
            value=row.get(key)
            values[key]=float(value) if value is not None and math.isfinite(float(value)) else None
        rows.append(dict(date=day,**values))
    return rows

def inspect(rows,bounds,symbol):
    dates=[r["date"] for r in rows]
    invalid=0
    for r in rows:
        try:
            o,h,l,c,a=[r[k] for k in FIELDS[:5]]
            if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0 for v in (o,h,l,c,a)) or h<max(o,l,c) or l>min(o,c):
                raise ValueError("OHLC")
            if symbol!="VIX" and (r["Volume"] is None or r["Volume"]<0 or any(r[k] is None or r[k]<0 for k in ("Dividends","Stock Splits"))):
                raise ValueError("Volume/actions")
        except (ValueError,TypeError,KeyError):
            invalid+=1
    cal=xc.get_calendar("XNYS",start=bounds["warmup"],end=bounds["end_exclusive"])
    expected={s.date().isoformat() for s in cal.sessions_in_range(bounds["warmup"],bounds["end"])}
    actual=set(dates)
    missing=sorted(expected-actual)
    extra=sorted(actual-expected)
    return dict(rows=len(rows),first=min(dates) if dates else None,last=max(dates) if dates else None,
                invalid_rows=invalid,duplicates=len(dates)-len(actual),ordered=dates==sorted(dates),
                missing_xnys_sessions=len(missing),extra_xnys_sessions=len(extra),
                missing_sample=missing[:5],extra_sample=extra[:5],
                status="unverified" if rows and not invalid and len(dates)==len(actual) and dates==sorted(dates) and not missing and not extra else "coverage_or_quality_issue",
                signal_eligible=False)

def store(symbol,bounds,rows,quality,path=DB):
    payload=json.dumps(rows,sort_keys=True,separators=(",",":"),allow_nan=False)
    digest=hashlib.sha256(payload.encode()).hexdigest()
    meta=dict(version=VERSION,source="yahoo_finance",symbol=symbol,universe_version=UNIVERSE_VERSION,
              bounds=bounds,quality=quality,adjustment="provider_raw_ohlc_and_adj_close",
              point_in_time_verified=False,signal_eligible=False)
    identity=hashlib.sha256(json.dumps([symbol,bounds,digest,VERSION],sort_keys=True).encode()).hexdigest()
    with sqlite3.connect(path,timeout=5) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS historical_snapshots (id TEXT PRIMARY KEY, symbol TEXT NOT NULL, fetched_at TEXT NOT NULL, sha256 TEXT NOT NULL, metadata TEXT NOT NULL, payload TEXT NOT NULL)")
        conn.execute("INSERT OR IGNORE INTO historical_snapshots VALUES (?,?,?,?,?,?)",(identity,symbol,datetime.now(timezone.utc).isoformat(),digest,json.dumps(meta,allow_nan=False),payload))
    return identity

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--symbols",nargs="+",default=["AAPL","SPY","VIX"])
    parser.add_argument("--store",action="store_true")
    args=parser.parse_args()
    if len(set(args.symbols))!=len(args.symbols) or any(s not in SYMBOLS for s in args.symbols):
        parser.error("Invalid symbol selection")
    bounds=window()
    print("WINDOW:",bounds,flush=True)
    for symbol in args.symbols:
        try:
            rows=fetch(symbol,bounds)
            quality=inspect(rows,bounds,symbol)
            result=dict(symbol=symbol,**quality)
            if args.store:
                result["snapshot_id"]=store(symbol,bounds,rows,quality)
            print(json.dumps(result,allow_nan=False),flush=True)
        except Exception as exc:
            print(json.dumps(dict(symbol=symbol,status="unavailable",error_type=type(exc).__name__,signal_eligible=False)),flush=True)
        time.sleep(3)

if __name__=="__main__":
    main()
