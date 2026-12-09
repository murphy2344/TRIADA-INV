"""Bounded, cached market-data adapters for the Telegram Mini App."""

from __future__ import annotations

import asyncio
import math
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from modules import charting


_CACHE: dict[str, tuple[float, Any]] = {}
_CACHE_LOCK = threading.Lock()
_TICKER_RE = re.compile(r"^[A-Z0-9.^=-]{1,15}$")
_PERIODS = {"1d", "5d", "1mo", "3mo", "6mo", "1y", "5y"}
MARKET_SYMBOLS = ("SPY", "QQQ", "BTC-USD")


def normalize_ticker(value: str) -> str:
    ticker = charting.resolve_ticker(str(value or "").strip())
    if not ticker or not _TICKER_RE.fullmatch(ticker):
        raise ValueError("invalid_ticker")
    return ticker


def normalize_period(value: str) -> str:
    value = str(value or "5d").strip().lower()
    return value if value in _PERIODS else "5d"


def _cached(key: str, ttl: int, loader: Callable[[], Any]) -> Any:
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1]
    value = loader()
    with _CACHE_LOCK:
        if len(_CACHE) >= 512:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = (time.monotonic() + ttl, value)
    return value


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def quote(ticker_raw: str, period: str = "5d") -> dict[str, Any] | None:
    ticker = normalize_ticker(ticker_raw)
    period = normalize_period(period)

    def load():
        interval = {"1d": "15m", "5d": "1h", "5y": "1wk"}.get(period, "1d")
        data = charting.get_sparkline_data(ticker, period=period, interval=interval)
        values = [_finite(value) for value in (data or {}).get("values", [])]
        values = [value for value in values if value is not None]
        if not values:
            latest = _latest_quote(ticker)
            if latest is None:
                return None
            price, day_change = latest
            return {
                "symbol": ticker, "price": price,
                "change_pct": day_change if period == "1d" else None,
                "day_change_pct": day_change, "history": [],
            }
        if len(values) > 240:
            values = [values[index * (len(values) - 1) // 239] for index in range(240)]
        return {
            "symbol": ticker,
            "price": values[-1],
            "change_pct": _finite(data.get("change_pct")),
            "history": values,
            "observed_at": data.get("observed_at"),
        }

    return _cached(f"quote:{ticker}:{period}", 180, load)


def _latest_quote(ticker: str) -> tuple[float, float | None] | None:
    return _cached(
        f"latest:{ticker}", 180,
        lambda: charting._fetch_finnhub_quote(ticker) or charting._fetch_twelve_data_quote(ticker),
    )


async def quotes(symbols: list[str], period: str = "5d") -> list[dict[str, Any]]:
    unique = []
    for raw in symbols:
        try:
            ticker = normalize_ticker(raw)
        except ValueError:
            continue
        if ticker not in unique:
            unique.append(ticker)
        if len(unique) >= 10:
            break
    results = []
    # The shared Yahoo guard already serializes calls. Explicit sequencing keeps
    # provider pressure and memory bounded on Render's free instance.
    for ticker in unique:
        item = await asyncio.to_thread(quote, ticker, period)
        if item:
            results.append(item)
    return results


def asset(ticker_raw: str, period: str = "1mo") -> dict[str, Any] | None:
    ticker = normalize_ticker(ticker_raw)
    period = normalize_period(period)

    def load():
        current = quote(ticker, period)
        if not current:
            return None
        info = charting._fetch_yfinance_info(ticker) or {}
        return {
            **current,
            "name": str(info.get("longName") or info.get("shortName") or ticker)[:120],
            "exchange": str(info.get("exchange") or info.get("fullExchangeName") or "")[:60],
            "currency": str(info.get("currency") or "")[:10],
            "instrument_type": str(info.get("quoteType") or "")[:25],
            "market_cap": _finite(info.get("marketCap")),
            "trailing_pe": _finite(info.get("trailingPE")),
            "forward_pe": _finite(info.get("forwardPE")),
            "fifty_two_week_low": _finite(info.get("fiftyTwoWeekLow")),
            "fifty_two_week_high": _finite(info.get("fiftyTwoWeekHigh")),
            "volume": _finite(info.get("volume")),
            "sector": str(info.get("sector") or "")[:80],
            "industry": str(info.get("industry") or "")[:100],
            "beta": _finite(info.get("beta")),
            "recommendation": str(info.get("recommendationKey") or "")[:30],
            "target_mean_price": _finite(info.get("targetMeanPrice")),
        }

    return _cached(f"asset:{ticker}:{period}", 300, load)


async def sectors() -> list[dict[str, Any]]:
    async def collect():
        from modules import sector_performance

        results = await sector_performance.fetch_all_sectors()
        available = {item["symbol"] for item in results}
        for ticker, name in sector_performance.SECTOR_ETFS.items():
            if ticker in available:
                continue
            latest = await asyncio.to_thread(_latest_quote, ticker)
            if latest and latest[1] is not None:
                price, daily_change = latest
                results.append({
                    "symbol": ticker, "name": name, "price": price,
                    "change_pct": daily_change, "week_change_pct": None,
                })
        return sorted(results, key=lambda item: item["change_pct"], reverse=True)

    return await asyncio.to_thread(_cached, "sectors", 300, lambda: asyncio.run(collect()))


async def research(portfolio: list[dict], watchlist: list[str]) -> dict[str, Any]:
    tickers = [str(item.get("ticker") or "") for item in portfolio]
    cache_key = "research:" + ",".join(sorted(set(tickers + watchlist))[:10])
    def load():
        # trade_ideas pulls in the heavier numerical stack. Loading it on
        # demand saves startup memory on Render and avoids coupling auth-only
        # API tests to optional market-analysis packages.
        from modules import trade_ideas

        return asyncio.run(trade_ideas.generate_trade_ideas(tickers, watchlist))
    return await asyncio.to_thread(_cached, cache_key, 600, load)


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()
