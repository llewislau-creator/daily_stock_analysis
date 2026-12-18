"""Read-only research snapshot access. No price or point-in-time certification."""
import hashlib
import json
import re
import sqlite3
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from contextlib import closing
from src.services.ati_backtest_history import DB, SYMBOLS, FIELDS, VERSION
from src.services.ati_stock_universe import UNIVERSE_VERSION

def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

def parse(value):
    def pairs(items):
        result = {}
        for k,v in items:
            if k in result:
                raise ValueError("Duplicate JSON key")
            result[k] = v
        return result
    def reject(value):
        raise ValueError("Nonfinite JSON")
    return json.loads(value, object_pairs_hook=pairs, parse_constant=reject)

def day(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
        raise ValueError("Invalid date")
    return date.fromisoformat(value)

def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True,timeout=5)

def verify(record):
    identity,symbol,fetched_at,sha,metadata,payload = record
    if symbol not in SYMBOLS or not isinstance(identity,str) or not re.fullmatch("[0-9a-f]{64}",identity):
        raise ValueError("Invalid identity")
    if digest(payload)!=sha:
        raise ValueError("Payload hash mismatch")
    meta=parse(metadata)
    rows=parse(payload)
    if not isinstance(meta,dict) or not isinstance(rows,list) or not rows:
        raise ValueError("Invalid snapshot structure")
    expected=dict(version=VERSION,source="yahoo_finance",symbol=symbol,universe_version=UNIVERSE_VERSION,
                  adjustment="provider_raw_ohlc_and_adj_close",point_in_time_verified=False,signal_eligible=False)
    for k,v in expected.items():
        if type(meta.get(k)) is not type(v) or meta[k]!=v:
            raise ValueError("Metadata mismatch: "+k)
    bounds=meta["bounds"]
    if set(bounds)!={"warmup","start","end","end_exclusive"}:
        raise ValueError("Invalid bounds")
    warmup,start,end,exclusive=(day(bounds[k]) for k in ("warmup","start","end","end_exclusive"))
    if not warmup<start<=end or exclusive!=end+timedelta(days=1):
        raise ValueError("Invalid window")
    if digest(json.dumps([symbol,bounds,sha,VERSION],sort_keys=True))!=identity:
        raise ValueError("Snapshot ID mismatch")
    stamp=datetime.fromisoformat(fetched_at)
    if stamp.tzinfo is None:
        raise ValueError("Missing fetch timezone")
    dates=[]
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"date",*FIELDS}:
            raise ValueError("Invalid row schema")
        dates.append(day(row["date"]))
        for key in FIELDS:
            value=row[key]
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value)):
                raise ValueError("Invalid numeric field")
    if min(dates)<warmup or max(dates)>end:
        raise ValueError("Row outside snapshot window")
    quality=meta["quality"]
    if type(quality.get("rows")) is not int or quality["rows"]!=len(rows) or quality.get("first")!=min(dates).isoformat() or quality.get("last")!=max(dates).isoformat() or quality.get("signal_eligible") is not False:
        raise ValueError("Quality metadata mismatch")
    return dict(id=identity,symbol=symbol,fetched_at=fetched_at,sha256=sha,metadata=meta,rows=rows,signal_eligible=False)

SQL="SELECT id,symbol,fetched_at,sha256,metadata,payload FROM historical_snapshots"

def read_snapshot(snapshot_id, *, path=DB):
    if not isinstance(snapshot_id,str) or not re.fullmatch("[0-9a-f]{64}",snapshot_id):
        raise ValueError("Invalid snapshot ID")
    with closing(connect(path)) as conn:
        record=conn.execute(SQL+" WHERE id=?",(snapshot_id,)).fetchone()
        if record is None:
            raise ValueError("Snapshot not found")
        return verify(record)

def build_manifest(bounds, *, symbols=SYMBOLS, path=DB):
    # Detach caller-owned bounds so returned manifests cannot mutate them.
    bounds=parse(canonical(bounds))
    symbols=tuple(symbols)
    if not symbols or len(set(symbols))!=len(symbols) or any(s not in SYMBOLS for s in symbols):
        raise ValueError("Invalid symbols")
    entries={}
    with closing(connect(path)) as conn:
        conn.execute("BEGIN")
        for symbol in symbols:
            candidates=conn.execute(SQL+" WHERE symbol=? ORDER BY fetched_at DESC,id DESC",(symbol,))
            for record in candidates:
                if parse(record[4]).get("bounds")!=bounds:
                    continue
                snap=verify(record)
                entries[symbol]=dict(id=snap["id"],sha256=snap["sha256"],
                                     metadata_sha256=digest(canonical(snap["metadata"])),
                                     fetched_at=snap["fetched_at"])
                break
            else:
                raise ValueError("Missing matching snapshot: "+symbol)
    manifest=dict(version="1",universe_version=UNIVERSE_VERSION,bounds=bounds,entries=entries,signal_eligible=False)
    return dict(**manifest,manifest_id=digest(canonical(manifest)))

def read_manifest(manifest, *, path=DB):
    if not isinstance(manifest,dict) or set(manifest)!={"version","universe_version","bounds","entries","signal_eligible","manifest_id"}:
        raise ValueError("Invalid manifest schema")
    body={k:v for k,v in manifest.items() if k!="manifest_id"}
    if body["version"]!="1" or body["universe_version"]!=UNIVERSE_VERSION or body["signal_eligible"] is not False or digest(canonical(body))!=manifest["manifest_id"]:
        raise ValueError("Manifest mismatch")
    entries=body["entries"]
    if not isinstance(entries,dict) or not entries or any(s not in SYMBOLS for s in entries):
        raise ValueError("Invalid manifest entries")
    result={}
    with closing(connect(path)) as conn:
        conn.execute("BEGIN")
        for symbol,entry in entries.items():
            if not isinstance(entry,dict) or set(entry)!={"id","sha256","metadata_sha256","fetched_at"}:
                raise ValueError("Invalid entry")
            record=conn.execute(SQL+" WHERE id=?",(entry["id"],)).fetchone()
            if record is None:
                raise ValueError("Missing pinned snapshot")
            snap=verify(record)
            if snap["symbol"]!=symbol or snap["sha256"]!=entry["sha256"] or snap["metadata"]["bounds"]!=body["bounds"] or digest(canonical(snap["metadata"]))!=entry["metadata_sha256"] or snap["fetched_at"]!=entry["fetched_at"]:
                raise ValueError("Pinned snapshot mismatch")
            result[symbol]=snap
    return result


def _freeze(value):
    from types import MappingProxyType
    if isinstance(value, dict):
        return MappingProxyType({k:_freeze(v) for k,v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value

class VerifiedSnapshotContext:
    """Job-local verified snapshots; trusted replay infrastructure only."""
    __slots__ = ("_manifest_id", "_bounds", "_snapshots")

    def __init__(self, manifest, *, path=DB):
        # Detach caller-owned manifest before verifying and retaining it.
        pinned = parse(canonical(manifest))
        snapshots = read_manifest(pinned, path=path)
        object.__setattr__(self, "_manifest_id", pinned["manifest_id"])
        object.__setattr__(self, "_bounds", _freeze(pinned["bounds"]))
        object.__setattr__(self, "_snapshots", _freeze(snapshots))

    def __setattr__(self, name, value):
        raise AttributeError("Verified context is read-only")

    def __delattr__(self, name):
        raise AttributeError("Verified context is read-only")

    @property
    def manifest_id(self):
        return self._manifest_id

    def cutoff(self, as_of):
        from src.services.ati_point_in_time import _cutoff_snapshots
        return _cutoff_snapshots(self._snapshots, self._bounds, as_of)

    def evaluate(self, as_of):
        from src.services.ati_dynamic_eligibility import _evaluate_snapshots
        return _evaluate_snapshots(self._snapshots, self._bounds, self._manifest_id, as_of)
