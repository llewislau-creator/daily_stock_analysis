"""Job-local simulated order lifecycle. No broker, cash or position mutation."""
from dataclasses import dataclass, replace
from enum import Enum
import re
from src.services.ati_historical_clock import historical_events, HistoricalEvent, EventKind
from src.services.ati_point_in_time import timestamp

class OrderStatus(str, Enum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"

@dataclass(frozen=True, slots=True)
class SimulatedOrder:
    order_id: str
    symbol: str
    side: str
    quantity: int
    decision_sequence: int
    submitted_at: str
    scheduled_at: str
    status: OrderStatus = OrderStatus.PENDING
    resolved_at: str | None = None
    reason: str | None = None
    signal_eligible: bool = False
    execution_eligible: bool = False
    point_in_time_verified: bool = False

class OrderManager:
    """Single-consumer state machine; caller supplies events in clock order."""
    def __init__(self, bounds):
        self._events = tuple(historical_events(bounds))
        self._cursor = 0
        self._current = None
        self._orders = {}

    def advance(self, event):
        if (type(event) is not HistoricalEvent or self._cursor >= len(self._events)
                or event != self._events[self._cursor]):
            raise ValueError("Unexpected clock event")
        for key, order in self._orders.items():
            if order.status is OrderStatus.PENDING and timestamp(order.scheduled_at) < timestamp(event.at):
                self._orders[key] = replace(order, status=OrderStatus.EXPIRED,
                                            resolved_at=event.at, reason="MISSED_OPEN")
        # A pending order cannot survive the transition away from its scheduled open.
        if self._current is not None and self._current.kind is EventKind.SESSION_OPEN:
            for key, order in self._orders.items():
                if order.status is OrderStatus.PENDING and order.scheduled_at == self._current.at:
                    self._orders[key] = replace(order, status=OrderStatus.EXPIRED,
                                                resolved_at=event.at, reason="MISSED_OPEN")
        self._current = event
        self._cursor += 1

    def submit(self, symbol, side, quantity):
        event = self._current
        if event is None or event.kind is not EventKind.STRATEGY_DECISION or event.next_execution_at is None:
            raise ValueError("No eligible decision event")
        if type(symbol) is not str or re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,14}", symbol) is None:
            raise ValueError("Invalid symbol")
        if type(side) is not str or side not in ("BUY", "SELL"):
            raise ValueError("Invalid side")
        if type(quantity) is not int or not 1 <= quantity <= 2**53-1:
            raise ValueError("Invalid quantity")
        if any(o.symbol == symbol and o.status is OrderStatus.PENDING for o in self._orders.values()):
            raise ValueError("Pending order already exists for symbol")
        key = f"ORD-{len(self._orders)+1:08d}"
        order = SimulatedOrder(key, symbol, side, quantity, event.sequence, event.at, event.next_execution_at)
        self._orders[key] = order
        return order

    def orders(self):
        return tuple(self._orders.values())

    def due(self):
        event = self._current
        if event is None or event.kind is not EventKind.SESSION_OPEN:
            return ()
        return tuple(o for o in self._orders.values()
                     if o.status is OrderStatus.PENDING and o.scheduled_at == event.at)

    def resolve(self, order_id, status, reason=None):
        """Record a simulated execution outcome; not proof of a fill."""
        order = self._orders[order_id]
        if order.status is not OrderStatus.PENDING:
            raise ValueError("Order is terminal")
        if type(status) is not OrderStatus or status not in (OrderStatus.FILLED, OrderStatus.REJECTED, OrderStatus.CANCELLED):
            raise ValueError("Invalid resolution")
        if status is not OrderStatus.CANCELLED and order not in self.due():
            raise ValueError("Resolution outside scheduled open")
        if status is OrderStatus.FILLED:
            if reason is not None:
                raise ValueError("Filled order cannot have rejection reason")
        elif type(reason) is not str or not reason.strip() or len(reason)>256:
            raise ValueError("Resolution reason required")
        updated = replace(order, status=status, resolved_at=self._current.at, reason=reason)
        self._orders[order_id] = updated
        return updated
