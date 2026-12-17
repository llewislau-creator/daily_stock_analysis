"""Fixed research universe; not a live liquidity ranking."""
UNIVERSE = (
    "AAPL","MSFT","GOOGL","AMZN","META","NVDA","AMD","AVGO","MU","QCOM","INTC",
    "PLTR","CRM","NOW","CRWD","PANW","JPM","GS","BAC","V","MA","TSLA","COST",
    "WMT","HD","CAT","GE","XOM","CVX","LLY",
)
UNIVERSE_VERSION = "1"

def select_symbols(symbols=None):
    if symbols is None:
        return UNIVERSE
    if not isinstance(symbols, (list, tuple)) or not 1 <= len(symbols) <= len(UNIVERSE):
        raise ValueError("Invalid universe selection")
    if any(not isinstance(s, str) or s not in UNIVERSE for s in symbols):
        raise ValueError("Symbol outside research universe")
    if len(set(symbols)) != len(symbols):
        raise ValueError("Duplicate symbol")
    return tuple(symbols)
