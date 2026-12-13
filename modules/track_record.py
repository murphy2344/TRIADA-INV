"""Signal horizons and metrics used by the recommendation track record."""

HORIZONS = {
    "macro": 72,
    "earnings": 24,
    "geopolitics": 48,
    "corporate": 48,
    "central_bank": 120,
    "commodity": 72,
    "regulatory": 48,
    "bonds": 72,
    "market_move": 24,
    "company": 48,
}


def horizon_for(category: str | None) -> int:
    return HORIZONS.get(category or "market_move", 24)

EVALUATION_COLUMNS = (
    "evaluated_at", "benchmark_symbol", "benchmark_start", "benchmark_pnl_percent",
    "matched_excess_percent", "round_trip_cost_bps", "net_pnl_percent",
)

# A documented sensitivity assumption, not measured broker execution costs.
ROUND_TRIP_COST_BPS = 20
_US_EQUITIES = frozenset({
    "AAPL", "AMD", "AMZN", "AVGO", "GOOG", "GOOGL", "JPM", "META", "MSFT",
    "NFLX", "NVDA", "QQQ", "TSLA", "VOO", "XOM",
})
_CRYPTO_USD = frozenset({"ADA-USD", "ETH-USD", "SOL-USD", "XRP-USD"})


def benchmark_for(ticker: str) -> str | None:
    if ticker in _US_EQUITIES:
        return "SPY"
    if ticker in _CRYPTO_USD:
        return "BTC-USD"
    return None
