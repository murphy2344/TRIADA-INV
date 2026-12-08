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
        data = charting.get_sparkline_data(ticker, period=period)
        if not data:
            price = charting.get_current_price(ticker)
            if price is None:
                return None
            return {"symbol": ticker, "price": price, "change_pct": None, "history": [price]}
        values = [_finite(value) for value in data.get("values", [])]
        values = [value for value in values if value is not None][-240:]
        if not values:
            return None
        return {
            "symbol": ticker,
            "price": values[-1],
            "change_pct": _finite(data.get("change_pct")),
            "history": values,
        }

    return _cached(f"quote:{ticker}:{period}", 180, load)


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
            "currency": str(info.get("currency") or "USD")[:10],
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
    def load():
        # Keep the lightweight Mini App API importable in health checks and the
        # offline test environment. The analytics dependency is only needed
        # when this endpoint is actually requested.
        from modules import sector_performance

        return asyncio.run(sector_performance.fetch_all_sectors())
    return await asyncio.to_thread(_cached, "sectors", 900, load)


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
