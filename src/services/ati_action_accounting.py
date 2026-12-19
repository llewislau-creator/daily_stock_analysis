"""Pure research corporate-action accounting; no ledger mutation or provider certification."""
from dataclasses import dataclass
from decimal import Decimal as D, Context, localcontext, ROUND_HALF_UP
from src.services.ati_cash_ledger import Position

@dataclass(frozen=True, slots=True)
class ActionQuote:
    position: Position
    cash_delta: D
    action: str
    signal_eligible: bool = False
    execution_eligible: bool = False
    point_in_time_verified: bool = False

def quote_action(position, action, value, *, price_basis, entitlement_confirmed=False):
    """Caller-supplied assumptions are not independently verified.
    Dividend value is per entitled share on the same share basis.
    Split value is new shares per old share. No fractional settlement.
    """
    if type(position) is not Position or type(position.quantity) is not int or not 1<=position.quantity<=2**53-1:
        raise ValueError("Invalid position")
    if type(position.symbol) is not str or not position.symbol:
        raise ValueError("Invalid symbol")
    basis=position.cost_basis
    if type(basis) is not D or not basis.is_finite() or not D(0)<=basis<=D("1e30"):
        raise ValueError("Invalid cost basis")
    if type(value) is not D or not value.is_finite() or not D("0.00000001")<=value<=D("1000000") or len(value.as_tuple().digits)>40:
        raise ValueError("Invalid action value")
    if price_basis!="confirmed_unadjusted" or entitlement_confirmed is not True:
        raise ValueError("Unverified basis or entitlement")
    with localcontext(Context(prec=80,rounding=ROUND_HALF_UP)):
        if basis!=basis.quantize(D(".01")):
            raise ValueError("Invalid cost basis precision")
        if action=="DIVIDEND":
            cash=(value*position.quantity).quantize(D(".01"))
            return ActionQuote(position,cash,action)
        if action not in ("SPLIT","REVERSE_SPLIT"):
            raise ValueError("Unsupported action")
        if (action=="SPLIT" and value<=1) or (action=="REVERSE_SPLIT" and value>=1):
            raise ValueError("Invalid split direction")
        shares=value*position.quantity
        if shares!=shares.to_integral_value() or not 1<=shares<=2**53-1:
            raise ValueError("Fractional or unsupported share count")
        return ActionQuote(Position(position.symbol,int(shares),basis),D("0.00"),action)
