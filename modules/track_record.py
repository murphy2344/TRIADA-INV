"""Signal horizons and metrics used by the recommendation track record."""

# signal_id carries a versioned quote reference without altering historical rows
# or the replicated PostgreSQL/SQLite schema. The suffix is the capture time.
ENTRY_PREFIX = "yf1m:"
VERIFIED = """substr(signal_id, 1, 5) = 'yf1m:' AND substr(ticker, length(ticker)-1) <> '=F'
    AND recommendation IN ('long','short') AND price_at_post > 0"""
SCORED = f"""({VERIFIED} AND evaluated_at IS NOT NULL AND price_after > 0
    AND abs(pnl_percent) <= 50 AND correct IS NOT NULL)"""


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


def evidence(rows):
    """Descriptive signal data only. Confidence is not a calibrated probability."""
    from statistics import mean, median
    from collections import defaultdict

    buckets = defaultdict(list)
    net = []
    for direction, hours, correct, after_cost in rows:
        buckets[direction.upper()].append((correct, after_cost))
        buckets[f"{hours} ч"].append((correct, after_cost))
        if after_cost is not None:
            net.append(after_cost)
    groups = []
    for label, sample in sorted(buckets.items()):
        costs = [v for _, v in sample if v is not None]
        groups.append(dict(label=label, n=len(sample), hit=round(100 * mean(v for v, _ in sample), 1),
                           net=round(mean(costs), 3) if costs else None, net_count=len(costs)))
    return dict(n=len(net), positive=sum(v > 0 for v in net),
                median_net=round(median(net), 3) if net else None,
                stress=round(mean(net) - ROUND_TRIP_COST_BPS / 100, 3) if net else None,
                groups=groups)
