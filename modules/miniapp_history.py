"""Bounded independent history feeds for Mini App charts."""

from modules import ops_events
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from config.config import ALPHA_VANTAGE_API_KEY, TWELVE_DATA_API_KEY
from modules.miniapp_chart import _number


_lock = threading.Lock()
_limits = {}
_intervals = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min",
              "1h": "1h", "1d": "1day", "1wk": "1week"}
_indices = {"^GSPC": "SPX", "^NDX": "NDX", "^DJI": "DJI"}
_crypto = {"BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "ADA-USD", "DOGE-USD",
           "AVAX-USD", "LINK-USD", "TRX-USD"}
_days = {"5d": 7, "1mo": 31, "3mo": 93, "6mo": 184, "1y": 366, "2y": 732, "5y": 1830, "10y": 3660}


def _reserve(provider, maximum, window):
    with _lock:
        now = time.monotonic()
        calls = [stamp for stamp in _limits.get(provider, []) if now - stamp < window]
        if len(calls) >= maximum:
            return False
        _limits[provider] = [*calls, now]
        return True


def _get(url, params):
    try:
        response = requests.get(url, params=params, timeout=5)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError):
        return None


def _bar(stamp, values, intraday):
    opening, high, low, close, volume = map(_number, values)
    if close is None:
        return None
    day = stamp.date().isoformat()
    return {"time": stamp.isoformat() if intraday else day, "session_date": day,
            "open": opening, "high": high, "low": low, "close": close,
            "volume": volume if volume is not None and volume >= 0 else None}


def _twelve(ticker, interval):
    if not TWELVE_DATA_API_KEY or not _reserve("twelve", 5, 60):
        return []
    symbol = _indices.get(ticker, ticker)
    payload = _get("https://api.twelvedata.com/time_series", {
        "symbol": symbol, "interval": _intervals[interval], "outputsize": 550,
        "apikey": TWELVE_DATA_API_KEY, "adjust": "splits",
    })
    ops_events.provider("Twelve Data", isinstance(payload, dict) and payload.get("status") != "error")
    if not isinstance(payload, dict) or payload.get("status") == "error":
        return []
    meta = payload.get("meta") or {}
    if meta.get("symbol") != symbol or (ticker in _indices and str(meta.get("type")).lower() != "index"):
        return []
    intraday = interval.endswith(("m", "h"))
    try:
        tz = ZoneInfo(meta.get("exchange_timezone", "")) if intraday else timezone.utc
        return _parse_rows(payload.get("values", []), tz, intraday)
    except (ValueError, KeyError, TypeError):
        return []


def _parse_rows(rows, tz, intraday):
    bars = []
    for row in rows:
        try:
            stamp = datetime.fromisoformat(row["datetime"])
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=tz)
            bar = _bar(stamp, [row.get(key) for key in ("open", "high", "low", "close", "volume")], intraday)
        except (ValueError, TypeError, KeyError):
            continue
        if bar:
            bars.append(bar)
    return sorted(bars, key=lambda bar: bar["time"])


def _alpha(ticker):
    if not ALPHA_VANTAGE_API_KEY or not re.fullmatch(r"[A-Z]{1,6}", ticker) or not _reserve("alpha", 8, 86400):
        return []
    payload = _get("https://www.alphavantage.co/query", {
        "function": "TIME_SERIES_DAILY", "symbol": ticker, "outputsize": "compact",
        "apikey": ALPHA_VANTAGE_API_KEY,
    })
    series = payload.get("Time Series (Daily)", {}) if isinstance(payload, dict) else {}
    ops_events.provider("Alpha Vantage", bool(series))
    rows = [{"datetime": day, "open": row.get("1. open"), "high": row.get("2. high"),
             "low": row.get("3. low"), "close": row.get("4. close"), "volume": row.get("5. volume")}
            for day, row in series.items() if isinstance(row, dict)]
    return _parse_rows(rows, timezone.utc, False)


def _coinbase(ticker, interval):
    granularity = {"1m": 60, "5m": 300, "15m": 900, "30m": 3600, "1h": 3600, "1d": 86400}.get(interval)
    if not granularity or not _reserve("coinbase", 10, 60):
        return []
    payload = _get(f"https://api.exchange.coinbase.com/products/{ticker}/candles", {"granularity": granularity})
    bars = []
    for row in payload if isinstance(payload, list) else []:
        try:
            timestamp, low, high, opening, close, volume = row
            bar = _bar(datetime.fromtimestamp(timestamp, timezone.utc),
                       (opening, high, low, close, volume), interval.endswith(("m", "h")))
        except (ValueError, TypeError, OSError, OverflowError):
            continue
        if bar:
            bars.append(bar)
    return sorted(bars, key=lambda bar: bar["time"])


def window(bars, period, resolution):
    if not bars:
        return []
    last_day = date.fromisoformat(bars[-1]["session_date"])
    if period == "1d" and resolution == "1d":
        return bars[-5:]
    first_day = last_day.replace(month=1, day=1) if period == "ytd" else last_day - timedelta(days=_days.get(period, 0))
    return [bar for bar in bars if bar["session_date"] >= first_day.isoformat()]


def fallback(ticker, period, interval, cache):
    if ticker in _crypto:
        daily = cache(f"cb:daily:{ticker}", 600, lambda: _coinbase(ticker, "1d"))
        bars = daily if interval == "1d" else cache(f"cb:{interval}:{ticker}", 180, lambda: _coinbase(ticker, interval))
        if bars:
            resolution = "1h" if interval == "30m" else interval
            return window(bars, period, resolution), daily, "Coinbase Exchange", resolution
        if daily:
            return window(daily, period, "1d"), daily, "Coinbase Exchange", "1d"
    elif ticker in _indices or re.fullmatch(r"[A-Z]{1,6}", ticker):
        daily = cache(f"td:daily:{ticker}", 900, lambda: _twelve(ticker, "1d"))
        bars = daily if interval == "1d" else cache(f"td:{interval}:{ticker}", 180, lambda: _twelve(ticker, interval))
        if bars:
            return window(bars, period, interval), daily, "Twelve Data", interval
        if daily:
            return window(daily, period, "1d"), daily, "Twelve Data", "1d"
        daily = cache(f"av:daily:{ticker}", 14400, lambda: _alpha(ticker))
        if daily:
            return window(daily, period, "1d"), daily, "Alpha Vantage", "1d"
    return [], [], "", interval
