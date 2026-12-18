"""Opt-in Cboe historical VIX fallback; research only."""
import csv
import io
import os
import time
from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock
from urllib.request import Request, urlopen

URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
TTL = 300
MAX_BYTES = 2_000_000
_lock = Lock()
_cache = None

def enabled():
    return os.getenv("ATI_VIX_CBOE_FALLBACK_ENABLED", "false").lower() == "true"

def fetch_cboe():
    with urlopen(Request(URL, headers={"User-Agent": "ATI research/1.0"}), timeout=30) as response:
        if response.geturl() != URL or response.status != 200:
            raise ValueError("Unexpected Cboe response")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Cboe CSV too large")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if reader.fieldnames != ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]:
        raise ValueError("Unexpected Cboe schema")
    rows = []
    for row in reader:
        rows.append(dict(date=datetime.strptime(row["DATE"], "%m/%d/%Y").date().isoformat(),
                         **{k.lower(): float(row[k]) for k in ("OPEN","HIGH","LOW","CLOSE")}))
    if len(rows) < 200:
        raise ValueError("Insufficient Cboe history")
    return dict(data=rows[-505:], price_adjustment="unadjusted", ohlc_synthesized=False)

def fallback_snapshot(summarize, expected_date):
    global _cache
    with _lock:
        if _cache is not None:
            stamp, day, snapshot = _cache
            if day == expected_date and time.monotonic() - stamp < TTL:
                return deepcopy(snapshot)
        snapshot = summarize("VIX", fetch_cboe())
        snapshot["data_source"] = "cboe_official"
        snapshot["signal_eligible"] = False
        if snapshot["status"] == "research_only" and snapshot["latest_date"] == expected_date and snapshot["rows"] >= 200:
            _cache = (time.monotonic(), expected_date, deepcopy(snapshot))
        return snapshot
