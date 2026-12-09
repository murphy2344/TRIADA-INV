"""Time-stamped OHLCV for the asset terminal."""

import math

from modules import charting


INTERVALS = {
    "1d": "5m", "5d": "30m", "1mo": "1d", "3mo": "1d", "6mo": "1d",
    "ytd": "1d", "1y": "1d", "2y": "1wk", "5y": "1wk", "10y": "1wk",
}


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def history(ticker, period, interval):
    frame = charting._fetch_yfinance_history(ticker, period=period, interval=interval, auto_adjust=False)
    if frame is None or frame.empty:
        return []
    bars = []
    intraday = interval.endswith("m")
    for stamp, row in frame.sort_index().tail(550).iterrows():
        close = _number(row.get("Close"))
        if close is None:
            continue
        volume = _number(row.get("Volume"))
        bars.append({
            "time": stamp.isoformat() if intraday else stamp.date().isoformat(),
            "session_date": stamp.date().isoformat(),
            "open": _number(row.get("Open")),
            "high": _number(row.get("High")),
            "low": _number(row.get("Low")),
            "close": close,
            "volume": volume if volume is not None and volume >= 0 else None,
        })
    return bars


def session_summary(daily, intraday=()):
    if not daily and not intraday:
        return None
    latest = intraday[-1] if intraday and (not daily or intraday[-1]["session_date"] >= daily[-1]["session_date"]) else daily[-1]
    date = latest["session_date"]
    prior = next((bar["close"] for bar in reversed(daily) if bar["session_date"] < date), None)
    daily_bar = next((bar for bar in reversed(daily) if bar["session_date"] == date), None)
    trade_bars = [bar for bar in intraday if bar["session_date"] == date]
    if not trade_bars and daily_bar:
        trade_bars = [daily_bar]
    highs = [bar["high"] for bar in trade_bars if bar["high"] is not None]
    lows = [bar["low"] for bar in trade_bars if bar["low"] is not None]
    volumes = [bar["volume"] for bar in trade_bars if bar["volume"] is not None]
    return {
        "date": date, "close": latest["close"], "previous_close": prior,
        "open": daily_bar["open"] if daily_bar else (trade_bars[0]["open"] if trade_bars else None),
        "high": max(highs) if highs else None,
        "low": min(lows) if lows else None,
        "volume": sum(volumes) if volumes and len(volumes) == len(trade_bars) else None,
    }
