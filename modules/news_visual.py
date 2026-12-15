"""One instrument per news graphic. Never combine providers or infer a proxy."""
from datetime import date, datetime, timezone

from modules import charting, editorial, miniapp_history, miniapp_market


def daily_series(raw, as_of=None):
    ticker = miniapp_market.normalize_ticker(raw)
    data = charting.get_sparkline_data(ticker, "1mo", interval="1d")
    if data:
        if not editorial.chart_points(data, ticker):
            return None
        day = date.fromisoformat(data["observed_at"])
        if not as_of or 0 <= (as_of - day).days <= 5:
            return {**data, "source": "Yahoo Finance"}

    # Same per-provider budgets and caches as the terminal. Alpha Vantage's
    # adapter discards symbol metadata, so don't use it for publication.
    if ticker in miniapp_history._crypto:
        bars = miniapp_market._cached(f"cb:daily:{ticker}", 600, lambda: miniapp_history._coinbase(ticker, "1d"))
        source = "Coinbase Exchange"
    elif ticker in miniapp_history._indices or (ticker.isascii() and ticker.isalpha() and len(ticker) <= 6):
        bars = miniapp_market._cached(f"td:daily:{ticker}", 900, lambda: miniapp_history._twelve(ticker, "1d"))
        source = "Twelve Data"
    else:
        return None
    bars = miniapp_history.window(bars, "1mo", "1d")
    dates = [bar["session_date"] for bar in bars]
    if len(dates) < 2 or dates != sorted(set(dates)):
        return None
    return dict(ticker=ticker, source=source, values=[bar["close"] for bar in bars],
                started_at=dates[0], observed_at=dates[-1])


def chart(raw, as_of=None):
    today = as_of or datetime.now(timezone.utc).date()
    data = daily_series(raw, today)
    if not data:
        return None
    latest = date.fromisoformat(data["observed_at"])
    if not 0 <= (today - latest).days <= 5:
        return None
    if data.get("started_at") and date.fromisoformat(data["started_at"]) >= latest:
        return None
    return editorial.render_chart(data, miniapp_market.normalize_ticker(raw))
