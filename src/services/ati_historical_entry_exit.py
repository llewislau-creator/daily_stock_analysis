"""Research entry and exit observations; no fills, cash or verified prices."""
from decimal import Decimal
from copy import deepcopy
from src.services.ati_mode_backtest import ModeBacktest
from src.services.ati_price_conversion import PriceConversionGate,positive
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_signal_replay import LOCKS

class HistoricalEntryExit:
    def __init__(self,context):
        self._mode=ModeBacktest(context)
        self._gate=PriceConversionGate(context)
        self._events=tuple(historical_events(context._bounds))
        self._cursor=0
        self._pending={}
        self._open={}
        self._review={}
        self._failed=False
        self._rows={}
        for symbol,snap in context._snapshots.items():
            rows=snap["rows"]
            dates=[r["date"] for r in rows]
            if dates==sorted(set(dates)):
                self._rows[symbol]={r["date"]:r for r in rows}

    def step(self,event,*,symbols=()):
        if self._failed: raise RuntimeError("Replay failed")
        if self._cursor>=len(self._events) or event!=self._events[self._cursor]:
            raise ValueError("Invalid event sequence")
        if symbols and event.kind!=EventKind.STRATEGY_DECISION:
            raise ValueError("Symbols only at decision")
        observations=[]
        def record(cid,status,reason,**extra):
            observations.append(dict(candidate_id=cid,status=status,reason=reason,at=event.at,**extra,**{k:False for k in LOCKS}))
        try:
            if event.kind==EventKind.STRATEGY_DECISION:
                for symbol in sorted(set(symbols)):
                    for c in self._mode.advance(symbol,event.at):
                        cid=c["candidate_id"]
                        if event.next_execution_at is None:
                            self._mode.transition(cid,"EXPIRED",event.at,reason="END_OF_HISTORY")
                            record(cid,"EXPIRED","END_OF_HISTORY")
                            continue
                        q=self._gate.convert(c)
                        if q["status"]!="research_only" or q["scheduled_at"]!=event.next_execution_at:
                            self._mode.transition(cid,"REJECTED",event.at,reason="PRICE_GATE")
                            record(cid,"REJECTED","PRICE_GATE",detail=q.get("reason"))
                        else:
                            self._pending[cid]=q
                            record(cid,"PENDING","NEXT_OPEN")
            elif event.kind==EventKind.SESSION_OPEN:
                for cid,q in list(self._pending.items()):
                    if q["scheduled_at"]>event.at: continue
                    status="REJECTED"; reason="INVALID_OPEN"; p=None
                    if q["scheduled_at"]<event.at: status,reason="EXPIRED","MISSED_OPEN"
                    else:
                        try:
                            row=self._rows[q["symbol"]][event.session]
                            p=positive(row["Open"])
                            lo,hi=(Decimal(q["levels"][k]) for k in ("entry_low","entry_high"))
                            if lo<=p<=hi: status,reason="OPEN","HYPOTHETICAL_OPEN"
                            else: reason="OUTSIDE_ENTRY_ZONE"
                        except (KeyError,ValueError,TypeError,ArithmeticError): pass
                    self._mode.transition(cid,status,event.at,reason=reason)
                    del self._pending[cid]
                    if status=="OPEN":
                        self._open[cid]=q
                    record(cid,status,reason,reference_price=str(p) if p is not None else None)
            elif event.kind==EventKind.SESSION_CLOSE:
                for cid,q in self._open.items():
                    try:
                        row=self._rows[q["symbol"]][event.session]
                        o,h,l,c=(positive(row[k]) for k in ("Open","High","Low","Close"))
                        if not l<=min(o,c)<=max(o,c)<=h: raise ValueError("Invalid bar")
                        levels=q["levels"]
                        hits=[k for k in ("stop_loss","target1","target2") if (l<=Decimal(levels[k]) if k=="stop_loss" else h>=Decimal(levels[k]))]
                        if hits: record(cid,"EXIT_OBSERVED","PRICE_LEVEL_TOUCH",hits=hits)
                    except (KeyError,ValueError,TypeError,ArithmeticError):
                        record(cid,"REVIEW_REQUIRED","INVALID_EXIT_BAR")
                    if q["scheduled_at"][:10]==event.session:
                        review=self._gate.boundary_review(q,event.at)
                        self._review[cid]=review
                        if review["status"]!="no_observed_issue": record(cid,"REVIEW_REQUIRED","CORPORATE_ACTION_BOUNDARY")
            self._cursor+=1
            return deepcopy(observations)
        except Exception:
            self._failed=True
            raise

    def snapshot(self):
        return deepcopy(dict(lifecycle=self._mode.snapshot(),pending=self._pending,open=self._open,boundary_reviews=self._review,failed=self._failed,events_processed=self._cursor,**{k:False for k in LOCKS}))
