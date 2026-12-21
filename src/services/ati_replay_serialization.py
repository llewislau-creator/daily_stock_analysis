"""Canonical research replay encoding; reject unknown and nonfinite values."""
import json
from decimal import Decimal
from dataclasses import is_dataclass,asdict

def _default(value):
    if isinstance(value,Decimal):
        if not value.is_finite(): raise ValueError("Nonfinite decimal")
        return str(value)
    if is_dataclass(value) and not isinstance(value,type):
        return asdict(value)
    if isinstance(value,(set,frozenset)):
        if not all(type(x) is str for x in value): raise TypeError("Unsupported set")
        return sorted(value)
    raise TypeError("Unsupported replay value: "+type(value).__name__)

def canonical_replay(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False,default=_default).encode("utf-8")
